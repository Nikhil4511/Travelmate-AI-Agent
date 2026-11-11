"""The workflow against a REAL PostgreSQL: durable checkpoints, restart-safe resume, run records, ownership, limits."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agents.langgraph.checkpoint import libpq_url, open_postgres_checkpointer
from app.agents.langgraph.deps import GraphDeps
from app.core.exceptions import NotFound, RateLimited
from app.llm import LLMGateway
from app.models import AgentExecutionLog, PlanningRun, Trip, User
from app.schemas.agents import TravelPlan
from app.services.discovery.demo import DemoDiscoveryProvider
from app.services.flights.demo import DemoFlightProvider
from app.services.hotels.demo import DemoHotelProvider
from app.services.planning import PlanningRunner
from app.services.weather.demo import DemoWeatherProvider
from tests.conftest import make_settings
from tests.fakes import ScriptedChatModel, ai
from tests.unit.test_workflow import BRIEF, TEXT, intent, itinerary_json

pytestmark = pytest.mark.integration
HAPPY = [ai(intent()), ai(json.dumps(BRIEF)), ai(itinerary_json())]


@pytest.fixture
async def maker(db_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(db_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def owner_and_trip(maker, email="owner@example.com") -> tuple[User, Trip]:
    async with maker() as s:
        user = User(email=email, password_hash="x")
        s.add(user)
        await s.flush()
        trip = Trip(user_id=user.id, title="t", destination_name="Lisbon", start_date=date(2027, 3, 1),
                    end_date=date(2027, 3, 3))
        s.add(trip)
        await s.commit()
        return user, trip


def runner_factory(db_url, maker, script, **settings_over):
    """Each call builds a brand-new session + checkpointer connection + graph, like a freshly started process."""
    model = ScriptedChatModel(script=list(script), calls=[])

    async def build(stack):
        settings = make_settings(**settings_over)
        saver = await stack.enter_async_context(open_postgres_checkpointer(db_url))
        session = await stack.enter_async_context(maker())

        def deps() -> GraphDeps:
            return GraphDeps(settings=settings, gateway=LLMGateway(settings, model_factory=lambda t: model),
                             flights=DemoFlightProvider(), hotels=DemoHotelProvider(),
                             weather=DemoWeatherProvider(), discovery=DemoDiscoveryProvider())

        return PlanningRunner(session, settings, deps, saver), session

    return build, model


async def open_runner(build):
    from contextlib import AsyncExitStack
    stack = AsyncExitStack()
    runner, session = await build(stack)
    return runner, session, stack


def test_libpq_url_conversion_keeps_credentials_and_query():
    assert libpq_url("postgresql+asyncpg://u:p%40ss@h:5432/db?sslmode=require") == \
        "postgresql://u:p%40ss@h:5432/db?sslmode=require"
    assert libpq_url("postgresql://u@h/db") == "postgresql://u@h/db"


async def test_run_completes_and_is_recorded_in_the_database(db_url, maker):
    user, trip = await owner_and_trip(maker)
    build, _ = runner_factory(db_url, maker, HAPPY)
    runner, session, stack = await open_runner(build)
    async with stack:
        outcome = await runner.start(user_id=user.id, trip_id=trip.id, user_text=TEXT)
        assert outcome.status == "completed" and outcome.plan_status == "complete"
        assert TravelPlan.model_validate(outcome.plan).review.verdict == "approve"

        run = (await session.execute(select(PlanningRun))).scalar_one()
        assert run.status == "completed" and run.total_tokens == 45 and run.finished_at is not None
        assert run.trip_id == trip.id and len(run.thread_id) == 32
        logs = (await session.execute(select(AgentExecutionLog).where(AgentExecutionLog.run_id == run.id))
                ).scalars().all()
        assert {entry.agent_name for entry in logs} == {"coordinator", "destination", "flights", "hotels", "weather",
                                                        "discovery", "budget", "itinerary", "critic", "final"}
        assert {entry.status for entry in logs} == {"succeeded"} and all(entry.latency_ms is not None for entry in logs)


async def test_a_finished_plan_is_readable_from_the_checkpoint_by_a_fresh_process(db_url, maker):
    user, trip = await owner_and_trip(maker)
    build, _ = runner_factory(db_url, maker, HAPPY)
    runner, _, stack = await open_runner(build)
    async with stack:
        started = await runner.start(user_id=user.id, trip_id=trip.id, user_text=TEXT)
    build2, model2 = runner_factory(db_url, maker, [])
    runner2, _, stack2 = await open_runner(build2)
    async with stack2:
        again = await runner2.get(user_id=user.id, run_id=started.run_id)
    assert again.status == "completed" and again.plan == started.plan and model2.calls == []


async def test_waiting_for_the_traveller_survives_a_restart_and_resumes_without_duplicate_logs(db_url, maker):
    user, trip = await owner_and_trip(maker)
    build, model = runner_factory(db_url, maker, [ai(intent(origin=None))])
    runner, session, stack = await open_runner(build)
    async with stack:
        paused = await runner.start(user_id=user.id, trip_id=trip.id, user_text=TEXT)
        assert paused.status == "awaiting_input" and paused.questions == ["Which city will you travel from?"]
        assert paused.plan is None
        run = (await session.execute(select(PlanningRun))).scalar_one()
        assert run.status == "awaiting_input" and run.finished_at is None
        before = len((await session.execute(select(AgentExecutionLog))).scalars().all())
    assert before == 1                                              # only the coordinator has run so far

    # "restart": nothing from the first runner (session, saver connection, graph, model) is reused
    build2, model2 = runner_factory(db_url, maker, [ai(intent()), ai(json.dumps(BRIEF)), ai(itinerary_json())])
    runner2, session2, stack2 = await open_runner(build2)
    async with stack2:
        status = await runner2.get(user_id=user.id, run_id=paused.run_id)
        assert status.status == "awaiting_input" and status.questions == paused.questions
        done = await runner2.resume(user_id=user.id, run_id=paused.run_id, answer="From Delhi please")
        assert done.status == "completed" and done.plan_status == "complete"
        assert "From Delhi please" in model2.calls[0]["messages"][1].content
        run = (await session2.execute(select(PlanningRun))).scalar_one()
        await session2.refresh(run)
        assert run.status == "completed" and run.finished_at is not None
        logs = (await session2.execute(select(AgentExecutionLog).where(AgentExecutionLog.run_id == run.id))
                ).scalars().all()
        agents = [entry.agent_name for entry in logs]
        assert agents.count("coordinator") == 2 and len(agents) == 11     # 1 + 10, nothing written twice


async def test_other_users_cannot_see_start_or_resume_someone_elses_run(db_url, maker):
    owner, trip = await owner_and_trip(maker)
    intruder, _ = await owner_and_trip(maker, "intruder@example.com")
    build, _ = runner_factory(db_url, maker, [ai(intent(origin=None))])
    runner, _, stack = await open_runner(build)
    async with stack:
        paused = await runner.start(user_id=owner.id, trip_id=trip.id, user_text=TEXT)
        with pytest.raises(NotFound) as foreign_get:
            await runner.get(user_id=intruder.id, run_id=paused.run_id)
        with pytest.raises(NotFound):
            await runner.resume(user_id=intruder.id, run_id=paused.run_id, answer="x")
        with pytest.raises(NotFound) as foreign_trip:
            await runner.start(user_id=intruder.id, trip_id=trip.id, user_text=TEXT)
        with pytest.raises(NotFound) as missing:
            await runner.get(user_id=owner.id, run_id=uuid.uuid4())
        assert foreign_get.value.message == missing.value.message          # indistinguishable from "does not exist"
        assert foreign_trip.value.message == "Trip not found."


async def test_resume_is_only_allowed_while_waiting(db_url, maker):
    user, trip = await owner_and_trip(maker)
    build, _ = runner_factory(db_url, maker, HAPPY)
    runner, _, stack = await open_runner(build)
    async with stack:
        done = await runner.start(user_id=user.id, trip_id=trip.id, user_text=TEXT)
        with pytest.raises(NotFound):
            await runner.resume(user_id=user.id, run_id=done.run_id, answer="again")


async def test_daily_run_limit_is_enforced_per_user(db_url, maker):
    user, trip = await owner_and_trip(maker)
    other, other_trip = await owner_and_trip(maker, "other@example.com")
    build, _ = runner_factory(db_url, maker, [ai(intent(origin=None))] * 3, user_daily_run_limit=2)
    runner, session, stack = await open_runner(build)
    async with stack:
        await runner.start(user_id=user.id, trip_id=trip.id, user_text=TEXT)
        await runner.start(user_id=user.id, trip_id=trip.id, user_text=TEXT)
        with pytest.raises(RateLimited):
            await runner.start(user_id=user.id, trip_id=trip.id, user_text=TEXT)
        await runner.start(user_id=other.id, trip_id=other_trip.id, user_text=TEXT)      # someone else is unaffected
        assert len((await session.execute(select(PlanningRun))).scalars().all()) == 3


async def test_whole_run_timeout_marks_the_run_failed_and_keeps_the_checkpoint(db_url, maker):
    user, trip = await owner_and_trip(maker)
    build, model = runner_factory(db_url, maker, [])
    model.hang = True
    runner, session, stack = await open_runner(build)
    async with stack:
        runner._settings.run_timeout_seconds = 0.2                                   # type: ignore[assignment]
        outcome = await runner.start(user_id=user.id, trip_id=trip.id, user_text=TEXT)
        assert outcome.status == "failed" and "too long" in outcome.reason
        run = (await session.execute(select(PlanningRun))).scalar_one()
        assert run.status == "failed" and run.finished_at is not None


async def test_a_programming_error_fails_the_run_record_and_is_not_swallowed(db_url, maker):
    user, trip = await owner_and_trip(maker)

    class Buggy(DemoFlightProvider):
        async def search(self, query):
            raise KeyError("bug")

    build, _ = runner_factory(db_url, maker, [ai(intent())])
    runner, session, stack = await open_runner(build)
    async with stack:
        original = runner._deps_factory

        def deps() -> GraphDeps:
            d = original()
            d.flights = Buggy()
            return d

        runner._deps_factory = deps
        with pytest.raises(KeyError):
            await runner.start(user_id=user.id, trip_id=trip.id, user_text=TEXT)
        run = (await session.execute(select(PlanningRun))).scalar_one()
        assert run.status == "failed"
