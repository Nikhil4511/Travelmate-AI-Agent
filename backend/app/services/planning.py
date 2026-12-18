"""Runs the planning workflow for a user's trip and records what happened.

Responsibilities kept out of the graph: who may run it (ownership, daily limit), the whole-run timeout, and writing
`planning_runs` / `agent_execution_logs`. The graph itself stays pure orchestration.

Persistence model: the LangGraph checkpoint (PostgreSQL) is the source of truth for workflow state and the final plan;
`planning_runs` is the queryable summary; `agent_execution_logs` has one row per agent attempt. A run that is waiting
for the traveller survives process restarts because its state lives in the checkpoint, not in memory.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import structlog
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.langgraph.deps import GraphDeps
from app.agents.langgraph.graph import build_graph, run_config
from app.core.config import Settings
from app.core.exceptions import ConflictError, NotFound, RateLimited
from app.models import AgentExecutionLog, PlanningRun, Trip, User
from app.observability import trace_scope
from app.repositories.trips import TripRepository

log = structlog.get_logger("planning")
_LOG_STATUS = {"ok": "succeeded", "failed": "failed", "retried": "retried", "needs_input": "skipped"}
MAX_ANSWER_CHARS = 2_000


@dataclass
class RunOutcome:
    run_id: uuid.UUID
    status: str                       # running | awaiting_input | completed | failed   (the planning_runs status)
    plan_status: str | None = None    # complete | partial (when a plan exists)
    questions: list[str] = field(default_factory=list)
    plan: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)
    reason: str | None = None         # why a run without a plan ended (user-safe)


def _one_line(value: str, limit: int) -> str:
    """Free text becomes one short printable line, so it cannot add lines of fake instructions to the request."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())[:limit]


def request_text(trip: Trip) -> str:
    """The traveller's saved trip as one natural-language request for the Coordinator.

    Only structured fields are used. Free-text preference values are length-capped and treated as data by the agents.
    """
    parts = [f"Plan a trip to {_one_line(trip.destination_name, 120)}"]
    if trip.origin:
        parts.append(f"from {_one_line(trip.origin, 120)}")
    parts.append(f"from {trip.start_date.isoformat()} to {trip.end_date.isoformat()}")
    travellers = f"{trip.adults} adult(s)" + (f" and {trip.children} child(ren)" if trip.children else "")
    parts.append(f"for {travellers}")
    if trip.budget_total is not None:
        parts.append(f"with a total budget of {trip.budget_total} {trip.currency}")
    text = " ".join(parts) + "."
    prefs = trip.preferences or {}
    raw = prefs.get("interests")
    interests = [_one_line(str(i), 40) for i in raw[:12]] if isinstance(raw, list) else []
    if interests:
        text += f" Interests: {', '.join(interests)}."
    if trip.currency != "INR":
        text += f" Show prices in {trip.currency}."
    if prefs.get("trip_type") == "one_way":
        text += " Flight type: one way."
    cabin = prefs.get("travel_class")
    if cabin in ("economy", "premium_economy", "business", "first"):
        text += f" Cabin class: {cabin.replace('_', ' ')}."
    if isinstance(prefs.get("pace"), str):
        text += f" Preferred pace: {prefs['pace'][:20]}."
    return text


class PlanningRunner:
    def __init__(self, db: AsyncSession, settings: Settings, deps_factory: Callable[[], GraphDeps] | None = None,
                 checkpointer: BaseCheckpointSaver[Any] | None = None) -> None:
        self._db, self._settings, self._deps_factory, self._saver = db, settings, deps_factory, checkpointer

    # ------------------------------------------------------------------ public API
    async def create_run(self, *, user_id: uuid.UUID, trip_id: uuid.UUID, status: str = "queued") -> PlanningRun:
        """Ownership + daily limit + a run row. Nothing is executed here (the API calls this, the worker executes)."""
        await TripRepository(self._db, user_id, max_trips=self._settings.max_trips_per_user).get(trip_id)  # ownership
        await self._enforce_daily_limit(user_id)
        active = (await self._db.execute(
            select(func.count()).select_from(PlanningRun)
            .where(PlanningRun.trip_id == trip_id, PlanningRun.status.in_(("queued", "running"))))).scalar_one()
        if active:
            raise ConflictError("This trip is already being planned.")
        run = PlanningRun(trip_id=trip_id, thread_id=uuid.uuid4().hex, status=status)
        self._db.add(run)
        await self._db.commit()
        return run

    async def start(self, *, user_id: uuid.UUID, trip_id: uuid.UUID, user_text: str) -> RunOutcome:
        run = await self.create_run(user_id=user_id, trip_id=trip_id, status="running")
        return await self._drive(run, self._initial_state(user_text))

    async def execute(self, run_id: uuid.UUID) -> RunOutcome:
        """Worker entry point. The caller (API) already checked ownership; the request text comes from the trip row."""
        run = (await self._db.execute(select(PlanningRun).where(PlanningRun.id == run_id))).scalar_one_or_none()
        if run is None:
            raise NotFound("Planning run not found.")
        if run.status != "queued":
            return self._stored_outcome(run)                  # a retried job must not run the workflow twice
        trip = (await self._db.execute(select(Trip).where(Trip.id == run.trip_id))).scalar_one_or_none()
        owner = (await self._db.execute(select(User.is_active).where(User.id == trip.user_id))
                 ).scalar_one_or_none() if trip else None
        if trip is None or not owner:                      # trip deleted or account disabled while the job waited
            run.status, run.reason, run.finished_at = "failed", "This trip is no longer available.", datetime.now(UTC)
            await self._db.commit()
            return self._stored_outcome(run)
        run.status = "running"
        await self._db.commit()
        return await self._drive(run, self._initial_state(request_text(trip)))

    async def execute_resume(self, run_id: uuid.UUID, answer: str) -> RunOutcome:
        run = (await self._db.execute(select(PlanningRun).where(PlanningRun.id == run_id))).scalar_one_or_none()
        if run is None:
            raise NotFound("Planning run not found.")
        if run.status != "running":
            return self._stored_outcome(run)
        return await self._drive(run, Command(resume=answer.strip()[:MAX_ANSWER_CHARS]))

    async def queue_answer(self, *, user_id: uuid.UUID, run_id: uuid.UUID) -> PlanningRun:
        """Mark an awaiting run as running (so a double submit is rejected); the worker then resumes it."""
        run = await self._owned_run(user_id, run_id)
        if run.status != "awaiting_input":
            raise ConflictError("This run is not waiting for an answer.")
        run.status = "running"
        await self._db.commit()
        return run

    async def run_row(self, *, user_id: uuid.UUID, run_id: uuid.UUID) -> PlanningRun:
        return await self._owned_run(user_id, run_id)

    async def mark_failed(self, run_id: uuid.UUID, reason: str) -> None:
        run = (await self._db.execute(select(PlanningRun).where(PlanningRun.id == run_id))).scalar_one_or_none()
        if run is not None and run.status in ("queued", "running"):
            run.status, run.reason, run.finished_at = "failed", reason[:300], datetime.now(UTC)
            await self._db.commit()

    @staticmethod
    def _initial_state(user_text: str) -> dict[str, Any]:
        return {"user_text": user_text, "today": date.today().isoformat(), "revision_count": 0,
                "clarification_rounds": 0, "status": "running"}

    @staticmethod
    def _stored_outcome(run: PlanningRun) -> RunOutcome:
        return RunOutcome(run.id, run.status, plan_status=run.plan_status, questions=list(run.questions),
                          plan=run.plan, warnings=list(run.warnings), reason=run.reason)

    async def resume(self, *, user_id: uuid.UUID, run_id: uuid.UUID, answer: str) -> RunOutcome:
        run = await self._owned_run(user_id, run_id)
        if run.status != "awaiting_input":
            raise NotFound("This run is not waiting for an answer.")      # same shape as a missing run
        run.status = "running"
        await self._db.commit()
        return await self._drive(run, Command(resume=answer.strip()[:MAX_ANSWER_CHARS]))

    async def get(self, *, user_id: uuid.UUID, run_id: uuid.UUID) -> RunOutcome:
        run = await self._owned_run(user_id, run_id)
        snapshot = await self._graph().aget_state(run_config(run.thread_id))
        return self._outcome(run, dict(snapshot.values), pending=[i for t in snapshot.tasks for i in t.interrupts])

    # ------------------------------------------------------------------ internals
    def _graph(self):  # type: ignore[no-untyped-def]
        if self._deps_factory is None or self._saver is None:
            raise RuntimeError("this PlanningRunner was built without a graph (API-side use only)")
        return build_graph(self._deps_factory(), self._saver)

    async def _owned_run(self, user_id: uuid.UUID, run_id: uuid.UUID) -> PlanningRun:
        row = (await self._db.execute(
            select(PlanningRun).join(Trip, Trip.id == PlanningRun.trip_id)
            .where(PlanningRun.id == run_id, Trip.user_id == user_id))).scalar_one_or_none()
        if row is None:
            raise NotFound("Planning run not found.")
        return row

    async def _enforce_daily_limit(self, user_id: uuid.UUID) -> None:
        since = datetime.now(UTC) - timedelta(days=1)
        used = (await self._db.execute(
            select(func.count()).select_from(PlanningRun).join(Trip, Trip.id == PlanningRun.trip_id)
            .where(Trip.user_id == user_id, PlanningRun.started_at >= since))).scalar_one()
        if used >= self._settings.user_daily_run_limit:
            raise RateLimited(f"Daily planning limit reached ({self._settings.user_daily_run_limit} runs).")

    async def _drive(self, run: PlanningRun, graph_input: Any) -> RunOutcome:
        graph, config = self._graph(), run_config(run.thread_id)
        try:
            with trace_scope("planning_run", travelmate_run_id=str(run.id), travelmate_trip_id=str(run.trip_id),
                             resumed=isinstance(graph_input, Command)):
                await asyncio.wait_for(graph.ainvoke(graph_input, config), timeout=self._settings.run_timeout_seconds)
        except TimeoutError:
            log.warning("run_timeout", run_id=str(run.id))
            await self._record(run, graph, status="failed")
            return RunOutcome(run.id, "failed", reason="The planning run took too long and was stopped.")
        except Exception:
            await self._record(run, graph, status="failed")          # keep the evidence, then fail loudly
            raise
        snapshot = await graph.aget_state(config)
        pending = [i for t in snapshot.tasks for i in t.interrupts]
        values = dict(snapshot.values)
        outcome = self._outcome(run, values, pending=pending)
        await self._record(run, graph, status=outcome.status, values=values, outcome=outcome)
        return outcome

    def _outcome(self, run: PlanningRun, values: dict[str, Any], *, pending: list[Any]) -> RunOutcome:
        warnings = list(values.get("warnings", []))
        if pending:
            payload = pending[0].value
            return RunOutcome(run.id, "awaiting_input", questions=list(payload.get("questions", [])),
                              warnings=warnings)
        plan = values.get("plan")
        if plan:
            return RunOutcome(run.id, "completed", plan_status=plan["status"], plan=plan, warnings=warnings)
        stages = values.get("stages", {})
        if stages.get("coordinator") == "needs_input":
            return RunOutcome(run.id, "failed", questions=list(values.get("questions", [])), warnings=warnings,
                              reason="More information is needed to plan this trip.")
        return RunOutcome(run.id, "failed", warnings=warnings, reason="The request could not be processed.")

    async def _record(self, run: PlanningRun, graph: Any, *, status: str, values: dict[str, Any] | None = None,
                      outcome: RunOutcome | None = None) -> None:
        if values is None:
            values = dict((await graph.aget_state(run_config(run.thread_id))).values)
        logged = (await self._db.execute(
            select(func.count()).select_from(AgentExecutionLog).where(AgentExecutionLog.run_id == run.id))).scalar_one()
        for record in values.get("runs", [])[logged:]:               # only attempts not yet written (resume-safe)
            self._db.add(AgentExecutionLog(
                run_id=run.id, agent_name=record["agent"][:60], status=_LOG_STATUS.get(record["status"], "failed"),
                latency_ms=record["duration_ms"], tokens_in=record["tokens_in"], tokens_out=record["tokens_out"],
                error_code=record["error_code"]))
        run.status = status
        if outcome is not None:
            run.plan, run.plan_status = outcome.plan, outcome.plan_status
            run.questions, run.warnings, run.reason = outcome.questions, outcome.warnings, (outcome.reason or None)
            if outcome.status == "completed":
                trip = (await self._db.execute(select(Trip).where(Trip.id == run.trip_id))).scalar_one()
                trip.status = "planned"
        run.revision_count = values.get("revision_count", 0)
        run.total_tokens = values.get("tokens_used", 0)
        if status in ("completed", "failed"):
            run.finished_at = datetime.now(UTC)
        await self._db.commit()

