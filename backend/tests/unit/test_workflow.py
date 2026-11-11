"""LangGraph workflow tests: routing, parallelism, HITL interrupt/resume, retries, timeouts, revision loop, budgets.

LLM calls use a scripted fake model; providers are the labelled demo providers or small fakes. State is checkpointed in
memory here; tests/integration/test_workflow_persistence.py repeats the key ones with a real PostgreSQL checkpointer.
"""

import asyncio
import json

import openai
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agents.langgraph.deps import GraphDeps
from app.agents.langgraph.graph import build_graph, run_config
from app.agents.langgraph.supervisor import decide, replannable_requests
from app.core.exceptions import ProviderTimeout
from app.llm import LLMGateway
from app.schemas.agents import TravelPlan
from app.schemas.discovery import DiscoveryQuery
from app.schemas.provider import Provenance
from app.schemas.weather import DailyWeather
from app.services.discovery.demo import DemoDiscoveryProvider
from app.services.flights.demo import DemoFlightProvider
from app.services.hotels.demo import DemoHotelProvider
from app.services.weather.demo import DemoWeatherProvider
from tests.conftest import make_settings
from tests.fakes import ScriptedChatModel, ai
from tests.unit.test_llm_gateway import status_error

TODAY = "2026-11-10"
TEXT = "Lisbon for 2 from Delhi, 1-3 March 2027, 5000 EUR, we love food"
INTENT = {"destination": "Lisbon", "origin": "Delhi", "start_date": "2027-03-01", "end_date": "2027-03-03",
          "travelers": 2, "budget_total": 5000, "currency": "EUR", "interests": ["food"], "missing_info": []}
BRIEF = {"overview": "A hilly coastal capital.", "attractions": ["Old town"], "hidden_gems": [],
         "best_seasons": ["Spring"], "cultural_notes": [], "alternatives": ["Porto"]}


def places():
    result = asyncio.run(DemoDiscoveryProvider().search(DiscoveryQuery(destination="Lisbon")))
    return {c: [p.place_id for p in result.items if p.category.value == c] for c in
            ("attraction", "restaurant", "cafe", "shopping", "experience")}


PLACES = places()


def itinerary_json(outdoor=True, days=3):
    sight = PLACES["attraction"][0] if outdoor else PLACES["cafe"][0]
    first = {"start_time": "10:00", "end_time": "11:00", "kind": "sightseeing", "title": "Visit", "place_id": sight,
             "notes": ""}
    lunch = {"start_time": "13:00", "end_time": "14:00", "kind": "meal", "title": "Lunch",
             "place_id": PLACES["restaurant"][0], "notes": ""}
    return json.dumps({"days": [{"day_number": i, "activities": [first, lunch]} for i in range(1, days + 1)]})


def intent(**kw):
    return json.dumps({**INTENT, **kw})


class RainyForecast(DemoWeatherProvider):
    async def forecast(self, query):
        res = await super().forecast(query)
        items = [DailyWeather(provider="rain", provenance=Provenance.DEMO, day=i.day, temp_min_c=8, temp_max_c=12,
                              precipitation_probability_pct=90, condition="rain", kind="forecast") for i in res.items]
        return res.model_copy(update={"items": items})


def make(script, *, saver=None, **over):
    model = ScriptedChatModel(script=list(script), calls=[])
    sleeps: list[float] = []

    async def no_sleep(seconds):
        sleeps.append(seconds)

    settings = over.pop("settings", None) or make_settings()
    deps = GraphDeps(settings=settings, gateway=LLMGateway(settings, model_factory=lambda tier: model),
                     flights=over.pop("flights", DemoFlightProvider()), hotels=over.pop("hotels", DemoHotelProvider()),
                     weather=over.pop("weather", DemoWeatherProvider()),
                     discovery=over.pop("discovery", DemoDiscoveryProvider()), sleep=no_sleep, **over)
    graph = build_graph(deps, saver or InMemorySaver())
    return graph, model, sleeps


async def start(graph, thread="t1"):
    return await graph.ainvoke({"user_text": TEXT, "today": TODAY}, run_config(thread))


HAPPY = [ai(intent()), ai(json.dumps(BRIEF)), ai(itinerary_json())]


# ------------------------------------------------------------------ supervisor (pure function)
@pytest.mark.parametrize("state,expected", [
    ({}, ["coordinator"]),
    ({"stages": {"coordinator": "failed"}}, ["__end__"]),
    ({"stages": {"coordinator": "needs_input"}}, ["ask_user"]),
    ({"stages": {"coordinator": "needs_input"}, "clarification_rounds": 3}, ["__end__"]),
    ({"stages": {"coordinator": "done"}}, ["destination", "flights", "hotels", "weather", "discovery"]),
    ({"stages": {"coordinator": "done", "destination": "done", "flights": "failed"}},
     ["hotels", "weather", "discovery"]),
    ({"stages": dict.fromkeys(("coordinator", "destination", "flights", "hotels", "weather", "discovery"), "done")},
     ["budget"]),
    ({"stages": dict.fromkeys(("coordinator", "destination", "flights", "hotels", "weather", "discovery", "budget"),
                              "done")}, ["itinerary"]),
    ({"stages": {"final": "done"}}, ["__end__"]),
])
def test_supervisor_routes_from_state_alone(state, expected):
    assert decide(state, max_revisions=2) == expected


def _reviewed(verdict, codes, revision=0, requests=("Fix X",)):
    stages = dict.fromkeys(("coordinator", "destination", "flights", "hotels", "weather", "discovery", "budget",
                            "itinerary", "critic"), "done")
    return {"stages": stages, "revision_count": revision,
            "review": {"verdict": verdict, "revision_requests": list(requests),
                       "issues": [{"severity": "error", "code": c} for c in codes]}}


def test_supervisor_revises_only_when_a_replan_can_help_and_the_limit_allows():
    assert decide(_reviewed("approve", []), max_revisions=2) == ["final"]
    assert decide(_reviewed("revise", ["OVERLAP"]), max_revisions=2) == ["revise"]
    assert decide(_reviewed("revise", ["OVERLAP"], revision=2), max_revisions=2) == ["final"]
    assert decide(_reviewed("revise", ["OVERLAP"]), max_revisions=0) == ["final"]
    assert decide(_reviewed("blocked", ["MISSING_INFO"]), max_revisions=2) == ["final"]


def test_over_budget_alone_never_loops_but_mixed_problems_do_without_the_budget_request():
    from app.agents.critic import REVISION_TEXT
    over = REVISION_TEXT["OVER_BUDGET"]
    assert decide(_reviewed("revise", ["OVER_BUDGET"], requests=(over,)), max_revisions=2) == ["final"]
    mixed = _reviewed("revise", ["OVER_BUDGET", "OVERLAP"], requests=(over, "Fix OVERLAP"))
    assert decide(mixed, max_revisions=2) == ["revise"]
    assert replannable_requests(mixed["review"]) == ["Fix OVERLAP"] and replannable_requests(None) == []


# ------------------------------------------------------------------ whole workflow
async def test_happy_path_runs_every_stage_in_order_and_returns_a_valid_plan():
    graph, model, _ = make(HAPPY)
    state = await start(graph)
    assert state["route_log"] == ["coordinator", "destination,flights,hotels,weather,discovery", "budget", "itinerary",
                                  "critic", "final", "__end__"]
    plan = TravelPlan.model_validate(state["plan"])
    assert plan.status == "complete" and state["status"] == "complete" and plan.review.verdict == "approve"
    assert {r["agent"] for r in state["runs"]} == {"coordinator", "destination", "flights", "hotels", "weather",
                                                   "discovery", "budget", "itinerary", "critic", "final"}
    assert all(r["status"] == "ok" for r in state["runs"]) and state["tokens_used"] == 45
    assert len(model.calls) == 3 and "SAMPLE data" in plan.summary


async def test_state_is_json_serialisable_so_it_can_be_checkpointed_and_stored():
    graph, _, _ = make(HAPPY)
    state = await start(graph)
    json.dumps({k: v for k, v in state.items()})          # raises if any live object leaked into the state


async def test_independent_research_really_runs_in_parallel():
    barrier = asyncio.Barrier(4)

    class Meeting:                                         # each provider waits until all four are running at once
        def __init__(self, inner, method):
            self.inner, self.method = inner, method
            self.name, self.capabilities = inner.name, inner.capabilities

        async def _call(self, query):
            await asyncio.wait_for(barrier.wait(), 2)
            return await getattr(self.inner, self.method)(query)

        search = forecast = _call

    graph, _, _ = make(HAPPY, flights=Meeting(DemoFlightProvider(), "search"),
                       hotels=Meeting(DemoHotelProvider(), "search"),
                       weather=Meeting(DemoWeatherProvider(), "forecast"),
                       discovery=Meeting(DemoDiscoveryProvider(), "search"))
    state = await start(graph)
    assert state["status"] == "complete"                   # a sequential run would deadlock on the barrier and time out


# ------------------------------------------------------------------ human in the loop
async def test_missing_information_pauses_for_the_traveller_and_resumes_from_the_checkpoint():
    graph, model, _ = make([ai(intent(origin=None)), *HAPPY])
    paused = await start(graph, "hitl")
    interrupt = paused["__interrupt__"][0].value
    assert interrupt["type"] == "clarification" and interrupt["questions"] == ["Which city will you travel from?"]
    assert "plan" not in paused and len(model.calls) == 1            # nothing downstream ran while waiting

    resumed = await graph.ainvoke(Command(resume="I am travelling from Delhi"), run_config("hitl"))
    assert "__interrupt__" not in resumed and resumed["status"] == "complete"
    assert "I am travelling from Delhi" in model.calls[1]["messages"][1].content   # the answer reached the model
    assert resumed["clarification_rounds"] == 1 and resumed["request"]["origin"] == "Delhi"


async def test_clarification_rounds_are_capped_and_the_run_ends_asking_instead_of_looping():
    graph, model, _ = make([ai(intent(origin=None))] * 4)
    state = await start(graph, "cap")
    for answer in ("hmm", "not sure", "dunno"):
        assert "__interrupt__" in state
        state = await graph.ainvoke(Command(resume=answer), run_config("cap"))
    assert "__interrupt__" not in state and state["status"] == "needs_input" and "plan" not in state
    assert state["questions"] and len(model.calls) == 4


async def test_blank_or_huge_answers_are_handled():
    graph, model, _ = make([ai(intent(origin=None)), ai(intent(origin=None)), *HAPPY])
    await start(graph, "blank")
    state = await graph.ainvoke(Command(resume="   "), run_config("blank"))            # nothing usable: asks again
    assert "__interrupt__" in state and state["clarification_rounds"] == 1
    await graph.ainvoke(Command(resume="Delhi " + "x" * 5000), run_config("blank"))
    assert len(model.calls[2]["messages"][1].content) < 4_000 + 400      # capped before reaching the model


# ------------------------------------------------------------------ failures, retries, timeouts
async def test_one_failed_research_step_degrades_the_plan_but_does_not_stop_it():
    class Down(DemoWeatherProvider):
        async def forecast(self, query):
            raise ProviderTimeout()

    graph, _, sleeps = make(HAPPY, weather=Down())
    state = await start(graph)
    weather_runs = [r for r in state["runs"] if r["agent"] == "weather"]
    assert [r["status"] for r in weather_runs] == ["retried", "retried", "failed"] and len(sleeps) == 2
    assert sleeps == [0.5, 1.0]                                                          # exponential backoff
    plan = TravelPlan.model_validate(state["plan"])
    assert plan.weather is None and plan.status == "partial" and state["stages"]["weather"] == "failed"
    assert any("weather is unavailable" in w for w in plan.warnings) and plan.itinerary is not None


async def test_transient_failure_is_retried_and_leaves_no_trace_in_the_plan():
    calls = {"n": 0}

    class Flaky(DemoFlightProvider):
        async def search(self, query):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ProviderTimeout()
            return await super().search(query)

    graph, _, _ = make(HAPPY, flights=Flaky())
    state = await start(graph)
    assert [r["status"] for r in state["runs"] if r["agent"] == "flights"] == ["retried", "ok"]
    plan = TravelPlan.model_validate(state["plan"])
    assert plan.status == "complete" and not any("unavailable" in w for w in plan.warnings)


async def test_permanent_errors_are_not_retried():
    class Broken(DemoHotelProvider):
        async def search(self, query):
            raise status_error(openai.AuthenticationError, 401)          # not an AppError: a bug must be loud

    graph, _, _ = make(HAPPY, hotels=Broken())
    with pytest.raises(openai.AuthenticationError):
        await start(graph)


async def test_a_hanging_step_times_out_and_is_retried_then_marked_failed():
    class Hang(DemoDiscoveryProvider):
        async def search(self, query):
            await asyncio.sleep(3600)

    settings = make_settings()
    settings.node_timeout_seconds = 0.05                                               # type: ignore[assignment]
    graph, _, _ = make(HAPPY, discovery=Hang(), settings=settings)
    state = await start(graph)
    runs = [r for r in state["runs"] if r["agent"] == "discovery"]
    assert [r["error_code"] for r in runs] == ["node_timeout"] * 3 and runs[-1]["status"] == "failed"
    plan = TravelPlan.model_validate(state["plan"])
    assert plan.places is None and plan.status == "partial"


async def test_unreadable_request_ends_the_run_as_failed_without_a_plan():
    graph, model, _ = make([status_error(openai.AuthenticationError, 401)])
    state = await start(graph)
    assert state["status"] == "failed" and "plan" not in state and state["route_log"] == ["coordinator", "__end__"]
    assert any("Could not understand" in w for w in state["warnings"])
    assert not any("sk-" in w for w in state["warnings"])


# ------------------------------------------------------------------ Critic-driven revision
async def test_critic_sends_the_plan_back_once_and_the_revised_plan_is_approved():
    graph, model, _ = make([ai(intent()), ai(json.dumps(BRIEF)), ai(itinerary_json(outdoor=True)),
                            ai(itinerary_json(outdoor=False))], weather=RainyForecast())
    state = await start(graph)
    assert state["revision_count"] == 1 and state["route_log"].count("revise") == 1
    assert state["route_log"][-5:] == ["revise", "itinerary", "critic", "final", "__end__"]
    feedback = model.calls[3]["messages"][0].content                                    # system prompt of the re-plan
    assert "reviewer found problems" in feedback and "WEATHER_CONFLICT" in feedback
    plan = TravelPlan.model_validate(state["plan"])
    assert plan.review.verdict == "approve" and plan.status == "complete"


async def test_revision_limit_stops_the_loop_and_delivers_a_partial_plan_with_the_issues():
    script = [ai(intent()), ai(json.dumps(BRIEF)), *[ai(itinerary_json(outdoor=True))] * 5]
    graph, model, _ = make(script, weather=RainyForecast())
    state = await start(graph)
    assert state["revision_count"] == 2 and len(model.calls) == 2 + 3               # max_revisions=2 -> 3 plans
    plan = TravelPlan.model_validate(state["plan"])
    assert plan.status == "partial" and plan.review.verdict == "revise"
    assert any(w.startswith("WEATHER_CONFLICT") for w in plan.warnings)


async def test_configured_zero_revisions_means_no_loop():
    settings = make_settings(max_revisions=0)
    graph, model, _ = make([ai(intent()), ai(json.dumps(BRIEF)), ai(itinerary_json())], weather=RainyForecast(),
                           settings=settings)
    state = await start(graph)
    assert state.get("revision_count", 0) == 0 and "revise" not in state["route_log"] and state["status"] == "partial"


async def test_over_budget_is_reported_not_looped():
    graph, model, _ = make([ai(intent(budget_total=100)), ai(json.dumps(BRIEF)), ai(itinerary_json())])
    state = await start(graph)
    plan = TravelPlan.model_validate(state["plan"])
    assert "revise" not in state["route_log"] and plan.status == "partial"
    assert any(w.startswith("OVER_BUDGET") for w in plan.warnings) and "over the stated budget" in plan.summary
    assert len(model.calls) == 3


# ------------------------------------------------------------------ token budget
async def test_run_token_budget_blocks_later_model_calls_and_the_plan_says_so():
    settings = make_settings(run_token_budget=1_000)
    graph, model, _ = make([ai(intent(), tokens=(900, 200))], settings=settings)       # coordinator alone overspends
    state = await start(graph)
    errors = {r["agent"]: r["error_code"] for r in state["runs"] if r["status"] == "failed"}
    assert errors == {"destination": "llm_budget_exceeded", "itinerary": "llm_budget_exceeded"}
    plan = TravelPlan.model_validate(state["plan"])
    assert plan.status == "partial" and plan.itinerary is None and len(model.calls) == 1
    assert not any(r["status"] == "retried" for r in state["runs"])                     # budget errors never retry


# ------------------------------------------------------------------ optional ADK destination specialist (Phase 7)
class FakeSpecialist:
    name = "destination_research"

    def __init__(self, data=None, error=None):
        self.data, self.error, self.calls = data, error, 0

    async def run(self, request):
        from app.agents.adapters.base import SpecialistOutput
        self.calls += 1
        if self.error:
            raise self.error
        return SpecialistOutput(data=self.data or BRIEF, tokens_in=10, tokens_out=5)


def test_destination_uses_the_adk_specialist_when_configured_and_the_gateway_otherwise():
    specialist = FakeSpecialist()
    graph, model, _ = make([ai(intent()), ai(itinerary_json())], destination_specialist=specialist)
    state = asyncio.run(start(graph))
    assert specialist.calls == 1 and state["stages"]["destination"] == "done" and state["plan"]["status"] == "complete"
    assert len(model.calls) == 2                      # coordinator + itinerary only: no gateway research call
    graph2, model2, _ = make(HAPPY)
    asyncio.run(start(graph2, "t2"))
    assert len(model2.calls) == 3                                 # default path unchanged


def test_adk_failure_makes_the_plan_partial_with_no_silent_fallback_to_the_gateway():
    from app.core.exceptions import LLMAuthError
    specialist = FakeSpecialist(error=LLMAuthError())
    graph, model, _ = make([ai(intent()), ai(itinerary_json())], destination_specialist=specialist)
    state = asyncio.run(start(graph))
    assert state["stages"]["destination"] == "failed" and state["plan"]["status"] == "partial"
    assert len(model.calls) == 2                                  # the gateway was NOT used as a hidden fallback
