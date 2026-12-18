"""Itinerary Planning Agent.

The model proposes a schedule using ONLY discovered places. `check_itinerary` (plain Python) then verifies ids,
opening hours, overlaps and travel feasibility. Errors go back to the model once, as codes and ids only; if the plan
is still invalid the agent FAILS instead of passing an unrealistic schedule on.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.agents.base import AgentResult, execute, failed, needs_input, ok
from app.agents.geo import estimate_travel_minutes, haversine_km
from app.agents.itinerary_rules import check_itinerary
from app.agents.prompts import load_prompt, untrusted
from app.llm import LLMGateway, LLMUsage, RunBudget
from app.schemas.agents import (
    Issue,
    ItineraryActivity,
    ItineraryDay,
    ItineraryPlan,
    TravelRequest,
    WeatherReport,
)
from app.schemas.discovery import Place

AGENT = "itinerary"
MAX_CORRECTIONS = 2


class ActivityDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_time: str
    end_time: str
    kind: Literal["sightseeing", "meal", "relaxation", "transit", "free_time"]
    title: str
    place_id: str | None
    notes: str


class DayDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day_number: int
    activities: list[ActivityDraft]


class ItineraryDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: list[DayDraft]


def to_plan(draft: ItineraryDraft) -> ItineraryPlan:
    return ItineraryPlan(days=[
        ItineraryDay(day_number=max(1, d.day_number), activities=[
            ItineraryActivity(start_time=a.start_time.strip(), end_time=a.end_time.strip(), kind=a.kind,
                              title=a.title.strip()[:120], place_id=a.place_id, notes=a.notes.strip())
            for a in d.activities])
        for d in draft.days
    ])


def _places_table(places: list[Place]) -> str:
    return "\n".join(f"{p.place_id} | {p.category.value} | {p.name} | {p.opens or 'unknown'} | "
                     f"{p.closes or 'unknown'} | {p.typical_visit_minutes or 'unknown'}" for p in places)


def _travel_table(places: list[Place], max_places: int = 24) -> str:
    """Minutes needed between every pair of places, from the SAME estimate the validator uses (so the model can
    satisfy it instead of guessing)."""
    chosen = places[:max_places]
    lines = []
    for a in chosen:
        pairs = [
            f"{b.place_id}="
            f"{estimate_travel_minutes(haversine_km(a.latitude, a.longitude, b.latitude, b.longitude))}"
            for b in chosen if b.place_id != a.place_id
        ]
        lines.append(f"{a.place_id}: " + ", ".join(pairs))
    return "\n".join(lines)


def _weather_table(weather: WeatherReport | None) -> str:
    if weather is None or not weather.days:
        return "No weather information available."
    return "\n".join(f"day {i}: {'outdoor OK' if d.outdoor_suitable else 'AVOID OUTDOOR'} ({d.weather.condition})"
                     for i, d in enumerate(weather.days, 1))


def _feedback(requests: Sequence[str]) -> str:
    """Critic revision requests (code-generated text only) for a re-plan."""
    if not requests:
        return ""
    return ("A reviewer found problems with the previous plan. Produce a corrected plan that fixes them:\n"
            + "\n".join(f"- {r[:300]}" for r in list(requests)[:12]))


def _corrections(issues: list[Issue]) -> str:
    lines = [f"- {i.code}{f' (day {i.day})' if i.day else ''}: {i.message}" for i in issues[:12]]
    return "Your previous plan was rejected for these problems. Fix all of them:\n" + "\n".join(lines)


async def run_itinerary_agent(
    gateway: LLMGateway, request: TravelRequest, places: list[Place], weather: WeatherReport | None = None, *,
    budget: RunBudget | None = None, feedback: Sequence[str] = (),
) -> AgentResult[ItineraryPlan]:
    async def body() -> AgentResult[ItineraryPlan]:
        nights = request.nights
        if not request.destination or nights is None or nights < 1:
            return needs_input(AGENT, [n for n, v in (("destination", request.destination),
                                                      ("travel dates", nights)) if not v])
        if not places:
            return failed(AGENT, "No candidate places are available to plan with.", "no_candidates")
        day_count = nights + 1
        prompt = load_prompt("itinerary_plan", 2)
        variables = {
            "day_count": day_count,
            "trip": untrusted("trip", f"{request.destination}; {day_count} days; interests: "
                                      f"{', '.join(request.interests) or 'none stated'}", max_chars=500),
            "places": untrusted("places", _places_table(places), max_chars=6_000),
            "travel": untrusted("travel_times", _travel_table(places), max_chars=8_000),
            "weather": untrusted("weather", _weather_table(weather), max_chars=2_000),
            "corrections": _feedback(feedback),
        }
        usages: list[LLMUsage] = []
        issues: list[Issue] = []
        for attempt in range(MAX_CORRECTIONS + 1):
            result = await gateway.structured(ItineraryDraft, prompt, variables, node=AGENT, budget=budget)
            usages += result.usages
            plan = to_plan(result.data)
            issues = check_itinerary(plan, places, day_count)
            errors = [i for i in issues if i.severity == "error"]
            if not errors:
                warnings = [f"{i.code}: {i.message}" for i in issues]
                return ok(AGENT, plan, warnings=warnings, usages=usages)
            if attempt < MAX_CORRECTIONS:
                variables["corrections"] = _corrections(errors)
        counts: dict[str, int] = {}
        for i in issues:
            if i.severity == "error":
                counts[i.code] = counts.get(i.code, 0) + 1
        why = ", ".join(f"{code} x{n}" for code, n in sorted(counts.items()))
        outcome: AgentResult[ItineraryPlan] = failed(
            AGENT, f"The AI could not produce a valid, realistic itinerary (rules not met: {why}).",
            "itinerary_invalid")
        outcome.warnings = [f"{i.code}" + (f" (day {i.day})" if i.day else "") for i in issues if i.severity == "error"]
        outcome.usages = usages
        return outcome

    return await execute(AGENT, body)
