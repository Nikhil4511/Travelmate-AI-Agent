"""Labelled itinerary scenarios for the Critic. Each case states which ERROR codes the rules must report, which warnings
must appear, and the verdict. Coordinates sit on a north-south line: 0.01 degrees of latitude is about 1.1 km.

The expectations come from the written rules (docs/PROVIDERS-independent: itinerary_rules.py, itinerary_geography.py),
not from running the code and copying its output.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas.agents import ItineraryPlan
from app.schemas.discovery import Place
from tests.unit.test_agents_critic_final import act, itinerary, mkplace

BASE_LAT = 38.70


def at(pid: str, north_deg: float = 0.0) -> Place:
    return mkplace(pid, BASE_LAT + north_deg)


def stops(offsets: list[float], times: list[tuple[str, str]]) -> tuple[list[Place], list]:
    """Places on the line plus one activity per place, in the given visiting order."""
    places = [at(f"p{i}", o) for i, o in enumerate(offsets)]
    return places, [act(s, e, pid=p.place_id) for p, (s, e) in zip(places, times, strict=True)]


FOUR_SLOTS = [("09:00", "10:00"), ("11:30", "12:30"), ("14:00", "15:00"), ("16:30", "17:30")]   # 90 min between stops
THREE_SLOTS = [("09:00", "10:00"), ("12:00", "13:00"), ("15:00", "16:00")]                    # 2 h between stops
def titled(title: str):
    return act("09:00", "10:00", pid="a").model_copy(update={"title": title})


QUIET = [act("09:30", "11:00", pid="a")]                                                       # a one-stop day


@dataclass(frozen=True)
class Case:
    name: str
    places: list[Place]
    plan: ItineraryPlan | None
    errors: frozenset[str] = frozenset()
    warnings: frozenset[str] = frozenset()          # must all appear
    absent: frozenset[str] = frozenset()            # must NOT appear (guards against false alarms)
    verdict: str = "approve"
    budget_total: str | None = None
    fixable_text: str | None = None                 # a phrase the revision requests must contain
    notes: str = field(default="", compare=False)


def _case_with_geometry(name, offsets, slots, **kw) -> Case:
    places, day1 = stops(offsets, slots)
    return Case(name, [at("a"), *places], itinerary(day1, QUIET, QUIET), **kw)


A = [at("a"), at("b", 0.001)]
CASES: list[Case] = [
    Case("clean compact day", A, itinerary([act("09:00", "10:00", pid="a"), act("10:30", "11:30", pid="b")], QUIET, QUIET),
         absent=frozenset({"ZIGZAG_ROUTE", "HEAVY_TRAVEL_DAY", "GEO_SPREAD", "DAY_TRAVEL_TOO_LONG"})),
    Case("overlapping activities", A, itinerary([act("09:00", "10:30", pid="a"), act("10:00", "11:00", pid="b")], QUIET, QUIET),
         errors=frozenset({"OVERLAP"}), verdict="revise"),
    Case("visit before the place opens", A, itinerary([act("08:00", "09:00", pid="a")], QUIET, QUIET),
         errors=frozenset({"OUTSIDE_OPENING_HOURS"}), verdict="revise"),
    Case("visit after the place closes", A, itinerary([act("17:30", "18:30", pid="a")], QUIET, QUIET),
         errors=frozenset({"OUTSIDE_OPENING_HOURS"}), verdict="revise"),
    Case("place that was never discovered", A, itinerary([act("09:00", "10:00", pid="ghost")], QUIET, QUIET),
         errors=frozenset({"UNKNOWN_PLACE"}), verdict="revise"),
    Case("meal without a place", A, itinerary([act("09:00", "10:00", "meal", None)], QUIET, QUIET),
         errors=frozenset({"MISSING_PLACE"}), verdict="revise"),
    Case("two far places with 15 minutes between", [at("a"), at("far", 0.10)],
         itinerary([act("09:00", "10:00", pid="a"), act("10:15", "11:15", pid="far")], QUIET, QUIET),
         errors=frozenset({"INFEASIBLE_TRAVEL"}), verdict="revise"),
    Case("link inside activity text", A,
         itinerary([titled("Visit www.example.com")], QUIET, QUIET),
         errors=frozenset({"UNSUPPORTED_LINK"}), verdict="revise"),
    Case("price claim inside activity text", A,
         itinerary([titled("Dinner for 45 EUR")], QUIET, QUIET),
         errors=frozenset({"UNSUPPORTED_PRICE_CLAIM"}), verdict="revise"),
    Case("nine activities in one day", A,
         itinerary([act(f"{9 + i:02d}:00", f"{10 + i:02d}:00", pid="a") for i in range(9)], QUIET, QUIET),
         errors=frozenset({"TOO_MANY_ACTIVITIES"}), verdict="revise"),
    Case("a day with nothing in it", A, itinerary([], QUIET, QUIET), errors=frozenset({"EMPTY_DAY"}), verdict="revise"),
    Case("only one day for a three day trip", A, itinerary(QUIET), errors=frozenset({"DAY_NUMBERS"}), verdict="revise"),
    _case_with_geometry("mild zigzag is a warning", [0, 0.05, 0.01, 0.06], FOUR_SLOTS,
                        warnings=frozenset({"ZIGZAG_ROUTE"}), notes="15.6 km walked, 6.7 km would do; 8.9 km wasted"),
    _case_with_geometry("severe zigzag is an error", [0, 0.20, 0.01, 0.21], FOUR_SLOTS,
                        errors=frozenset({"ZIGZAG_ROUTE", "DAY_TRAVEL_TOO_LONG"}), verdict="revise",
                        fixable_text="ZIGZAG_ROUTE"),
    _case_with_geometry("a day of long hops is only a warning", [0, 0.2, 0.4], THREE_SLOTS,
                        warnings=frozenset({"HEAVY_TRAVEL_DAY"}), absent=frozenset({"ZIGZAG_ROUTE"})),
    _case_with_geometry("a day of too much travel is an error", [0, 0.2, 0.4, 0.6], FOUR_SLOTS,
                        errors=frozenset({"DAY_TRAVEL_TOO_LONG"}), absent=frozenset({"ZIGZAG_ROUTE"}), verdict="revise"),
    Case("one place far from all others", [at("a"), at("b", 0.001), at("c", 0.002), at("outlier", 0.55)],
         itinerary([act("09:00", "10:00", pid="a"), act("10:30", "11:30", pid="b"), act("12:00", "13:00", pid="c")],
                   [act("09:30", "11:00", pid="outlier")], QUIET),
         warnings=frozenset({"GEO_SPREAD"})),
    Case("no itinerary at all", A, None, errors=frozenset({"NO_ITINERARY"}), verdict="blocked"),
    Case("estimate above the budget", A, itinerary([act("09:00", "10:00", pid="a")], QUIET, QUIET),
         errors=frozenset({"OVER_BUDGET"}), verdict="revise", budget_total="500", fixable_text="cheaper"),
]

