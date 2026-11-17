"""Graph nodes. Each wraps one agent with a timeout, bounded retries for transient failures, and run accounting.

A node never raises for an expected failure: it records the failure in the state so the supervisor can route around it
(for example, a weather outage must not stop the itinerary). Programming errors still propagate and fail the run loudly.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Any

import structlog
from langgraph.types import interrupt

from app.agents.base import AgentResult, AgentStatus, failed
from app.agents.budget import run_budget_agent
from app.agents.coordinator import run_coordinator_agent
from app.agents.critic import run_critic_agent
from app.agents.destination import run_destination_agent
from app.agents.destination_adk import run_destination_agent_adk
from app.agents.discovery import run_discovery_agent
from app.agents.final import run_final_agent
from app.agents.flights import run_flight_agent
from app.agents.hotels import run_hotel_agent
from app.agents.itinerary import run_itinerary_agent
from app.agents.langgraph.deps import RETRYABLE_CODES, GraphDeps
from app.agents.langgraph.state import PlanState, dump
from app.agents.langgraph.supervisor import decide, replannable_requests
from app.agents.selection import pick_flight, pick_hotel
from app.agents.weather import run_weather_agent
from app.llm import RunBudget
from app.schemas.agents import (
    BudgetPlan,
    CoordinatorOutput,
    CriticReport,
    DestinationBrief,
    DiscoveryReport,
    FlightReport,
    HotelReport,
    ItineraryPlan,
    TravelRequest,
    WeatherReport,
)
from app.services.costs import research_costs

log = structlog.get_logger("workflow")
MAX_ANSWER_CHARS = 2_000


class Nodes:
    def __init__(self, deps: GraphDeps) -> None:
        self.deps = deps

    # ------------------------------------------------------------------ plumbing
    async def _call[T](
        self, name: str, make: Callable[[], Awaitable[AgentResult[T]]],
    ) -> tuple[AgentResult[T], list[dict[str, Any]]]:
        """Run an agent with a per-attempt timeout; retry transient failures with exponential backoff."""
        deps, records = self.deps, []
        result: AgentResult[T]
        for attempt in range(deps.max_node_retries + 1):
            try:
                result = await asyncio.wait_for(make(), timeout=deps.settings.node_timeout_seconds)
            except TimeoutError:
                result = failed(name, "This step took too long.", "node_timeout")
            will_retry = (result.run.status is AgentStatus.FAILED and result.run.error_code in RETRYABLE_CODES
                          and attempt < deps.max_node_retries)
            records.append({
                "agent": name, "attempt": attempt, "status": "retried" if will_retry else result.run.status.value,
                "duration_ms": result.run.duration_ms, "tokens_in": result.run.tokens_in,
                "tokens_out": result.run.tokens_out, "error_code": result.run.error_code,
            })
            if not will_retry:
                break
            log.warning("node_retry", agent=name, attempt=attempt + 1, error_code=result.run.error_code)
            await deps.sleep(deps.backoff_seconds * 2**attempt)
        return result, records

    @staticmethod
    def _tokens(records: list[dict[str, Any]]) -> int:
        return sum(r["tokens_in"] + r["tokens_out"] for r in records)

    def _finish(
        self, key: str, name: str, result: AgentResult[Any], records: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """State update common to every worker."""
        update: dict[str, Any] = {"runs": records, "tokens_used": self._tokens(records)}
        if result.ok and result.data is not None:
            update[key] = dump(result.data)
            update["stages"] = {name: "done"}
        else:
            update[key] = None
            update["stages"] = {name: "failed"}
            update["warnings"] = [f"{name.replace('_', ' ')} is unavailable: "
                                  f"{result.error or 'the step did not complete'}"]
        return update

    @staticmethod
    def _request(state: PlanState) -> TravelRequest:
        return TravelRequest.model_validate(state["request"])

    def _budget(self, state: PlanState) -> RunBudget:
        return RunBudget(limit=self.deps.settings.run_token_budget, used=state.get("tokens_used", 0))

    # ------------------------------------------------------------------ supervisor
    async def supervisor(self, state: PlanState) -> dict[str, Any]:
        chosen = decide(dict(state), max_revisions=self.deps.max_revisions)
        log.info("supervisor_route", next=chosen)
        return {"next": chosen, "route_log": [",".join(chosen)]}

    # ------------------------------------------------------------------ understanding the request
    async def coordinator(self, state: PlanState) -> dict[str, Any]:
        text = "\n".join([state["user_text"], *state.get("clarifications", [])])
        today = date.fromisoformat(state["today"])
        result, records = await self._call(
            "coordinator", lambda: run_coordinator_agent(self.deps.gateway, text, today=today,
                                                         budget=self._budget(state)))
        update: dict[str, Any] = {"runs": records, "tokens_used": self._tokens(records)}
        if result.data is None:                                        # the model could not process the request
            update |= {"stages": {"coordinator": "failed"}, "status": "failed",
                       "warnings": [f"Could not understand the request: {result.error}"]}
            return update
        out: CoordinatorOutput = result.data
        update |= {"coordinator": dump(out), "request": dump(out.request), "questions": out.questions,
                   "stages": {"coordinator": "done" if out.ready else "needs_input"},
                   "warnings": out.assumptions}
        if not out.ready:
            update["status"] = "needs_input"
        return update

    async def ask_user(self, state: PlanState) -> dict[str, Any]:
        """Human-in-the-loop: pause until the traveller answers. The graph state is checkpointed while waiting."""
        answer = interrupt({"type": "clarification", "questions": state.get("questions", [])})
        text = str(answer).strip()[:MAX_ANSWER_CHARS] if answer is not None else ""
        return {"clarifications": [text] if text else [], "stages": {"coordinator": None},
                "clarification_rounds": state.get("clarification_rounds", 0) + 1, "status": "running"}

    # ------------------------------------------------------------------ parallel research
    async def destination(self, state: PlanState) -> dict[str, Any]:
        request, budget = self._request(state), self._budget(state)
        specialist = self.deps.destination_specialist
        if specialist is not None:
            result, records = await self._call(
                "destination", lambda: run_destination_agent_adk(specialist, request, budget=budget))
        else:
            result, records = await self._call(
                "destination", lambda: run_destination_agent(self.deps.gateway, request, budget=budget))
        return self._finish("destination", "destination", result, records)

    async def flights(self, state: PlanState) -> dict[str, Any]:
        request = self._request(state)
        result, records = await self._call("flights", lambda: run_flight_agent(self.deps.flights, request))
        return self._finish("flights", "flights", result, records)

    async def hotels(self, state: PlanState) -> dict[str, Any]:
        request = self._request(state)
        result, records = await self._call("hotels", lambda: run_hotel_agent(self.deps.hotels, request))
        return self._finish("hotels", "hotels", result, records)

    async def weather(self, state: PlanState) -> dict[str, Any]:
        request = self._request(state)
        result, records = await self._call("weather", lambda: run_weather_agent(self.deps.weather, request))
        return self._finish("weather", "weather", result, records)

    async def discovery(self, state: PlanState) -> dict[str, Any]:
        request = self._request(state)
        result, records = await self._call("discovery", lambda: run_discovery_agent(self.deps.discovery, request))
        return self._finish("places", "discovery", result, records)

    # ------------------------------------------------------------------ planning and review
    async def budget(self, state: PlanState) -> dict[str, Any]:
        request = self._request(state)
        flights = FlightReport.model_validate(state["flights"]) if state.get("flights") else None
        hotels = HotelReport.model_validate(state["hotels"]) if state.get("hotels") else None
        researched = {}
        if self.deps.web_search is not None and request.destination:
            researched = await research_costs(self.deps.web_search, self.deps.converter, request.destination,
                                              request.currency)
        result, records = await self._call("budget", lambda: run_budget_agent(
            request, flight=pick_flight(flights), hotel=pick_hotel(hotels), researched=researched,
            flight_alternatives=flights.options if flights else (),
            hotel_alternatives=[h.option for h in hotels.hotels] if hotels else (),
            converter=self.deps.converter))
        return self._finish("budget", "budget", result, records)

    async def itinerary(self, state: PlanState) -> dict[str, Any]:
        request, budget = self._request(state), self._budget(state)
        places = DiscoveryReport.model_validate(state["places"]).places if state.get("places") else []
        weather = WeatherReport.model_validate(state["weather"]) if state.get("weather") else None
        feedback = state.get("revision_requests", [])
        result, records = await self._call("itinerary", lambda: run_itinerary_agent(
            self.deps.gateway, request, places, weather, budget=budget, feedback=feedback))
        return self._finish("itinerary", "itinerary", result, records)

    async def critic(self, state: PlanState) -> dict[str, Any]:
        data: dict[str, Any] = dict(state)

        def load(model: Any, key: str) -> Any:
            return model.model_validate(data[key]) if data.get(key) else None

        request = self._request(state)
        result, records = await self._call("critic", lambda: run_critic_agent(
            request, itinerary=load(ItineraryPlan, "itinerary"), places=load(DiscoveryReport, "places"),
            budget=load(BudgetPlan, "budget"), weather=load(WeatherReport, "weather"),
            flights=load(FlightReport, "flights"), hotels=load(HotelReport, "hotels"),
            destination=load(DestinationBrief, "destination"), now=datetime.now(UTC)))
        return self._finish("review", "critic", result, records)

    async def revise(self, state: PlanState) -> dict[str, Any]:
        """Send the workflow back: reopen itinerary and critic with the Critic's code-generated requests."""
        review = state.get("review")
        count = state.get("revision_count", 0) + 1
        log.info("revision", number=count, max=self.deps.max_revisions)
        return {"revision_count": count, "revision_requests": replannable_requests(review),
                "stages": {"itinerary": None, "critic": None}, "itinerary": None, "review": None}

    async def final(self, state: PlanState) -> dict[str, Any]:
        data: dict[str, Any] = dict(state)

        def load(model: Any, key: str) -> Any:
            return model.model_validate(data[key]) if data.get(key) else None

        request = self._request(state)
        result, records = await self._call("final", lambda: run_final_agent(
            request, destination=load(DestinationBrief, "destination"), flights=load(FlightReport, "flights"),
            hotels=load(HotelReport, "hotels"), weather=load(WeatherReport, "weather"),
            places=load(DiscoveryReport, "places"), budget=load(BudgetPlan, "budget"),
            itinerary=load(ItineraryPlan, "itinerary"), review=load(CriticReport, "review"),
            extra_warnings=[w for w in state.get("warnings", []) if "is unavailable" in w],
            degraded="failed" in state.get("stages", {}).values()))
        update = self._finish("plan", "final", result, records)
        update["status"] = result.data.status if result.data is not None else "failed"
        return update
