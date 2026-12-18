"""Rules every itinerary must satisfy. Used by the Itinerary agent (to correct the model) and the Critic (to verify).

Plain Python so the check cannot be talked out of a verdict. Messages contain codes, day numbers and place ids only,
never model-written text, so they are safe to feed back to the model.
"""

from __future__ import annotations

import re
from typing import Literal

from app.agents.geo import estimate_travel_minutes, haversine_km
from app.schemas.agents import Issue, ItineraryActivity, ItineraryPlan
from app.schemas.discovery import Place

DAY_START, DAY_END = 7 * 60, 23 * 60
MAX_ACTIVITIES_PER_DAY = 8
MAX_NOTE_CHARS = 200
MUST_REFERENCE_PLACE = ("sightseeing", "meal")
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_URL = re.compile(r"(?i)https?://|www\.|\.(com|net|org|io)\b")
_MONEY = re.compile(r"(?i)[$€£₹¥]|\b\d[\d.,]*\s?(usd|eur|gbp|inr|jpy|dollars?|euros?|rupees?)\b")


def _safe_id(value: str) -> str:
    """Model-written text must not travel back into a prompt unfiltered: keep only id-like characters."""
    return re.sub(r"[^A-Za-z0-9_\-]", "", value)[:40]


def minutes(hhmm: str) -> int | None:
    m = _HHMM.match(hhmm)
    return int(m[1]) * 60 + int(m[2]) if m else None


def check_itinerary(plan: ItineraryPlan, places: list[Place], day_count: int) -> list[Issue]:
    known = {p.place_id: p for p in places}
    issues: list[Issue] = []

    def add(code: str, message: str, day: int | None = None,
            severity: Literal["error", "warning", "info"] = "error") -> None:
        issues.append(Issue(severity=severity, code=code, message=message, day=day))

    numbers = [d.day_number for d in plan.days]
    if numbers != list(range(1, day_count + 1)):
        add("DAY_NUMBERS", f"expected days 1..{day_count} in order, got {numbers}")

    for day in plan.days:
        n = day.day_number
        if not day.activities:
            add("EMPTY_DAY", "day has no activities", n)
        if len(day.activities) > MAX_ACTIVITIES_PER_DAY:
            add("TOO_MANY_ACTIVITIES", f"more than {MAX_ACTIVITIES_PER_DAY} activities", n)
        previous: tuple[ItineraryActivity, int, int] | None = None
        for act in day.activities:
            start, end = minutes(act.start_time), minutes(act.end_time)
            if start is None or end is None:
                add("BAD_TIME", "times must be HH:MM", n)
                previous = None
                continue
            if end <= start:
                add("TIME_ORDER", f"activity at {act.start_time} ends before it starts", n)
            if start < DAY_START or end > DAY_END:
                add("OUTSIDE_DAY_WINDOW", f"activity at {act.start_time} is outside 07:00-23:00", n, "warning")
            place = known.get(act.place_id) if act.place_id else None
            if act.place_id and place is None:
                add("UNKNOWN_PLACE", f"place_id {_safe_id(act.place_id)!r} was not among the discovered places", n)
            if act.kind in MUST_REFERENCE_PLACE and not act.place_id:
                add("MISSING_PLACE", f"{act.kind} at {act.start_time} must reference a discovered place", n)
            if place and place.opens and place.closes:
                opens, closes = minutes(place.opens), minutes(place.closes)
                if opens is not None and closes is not None and (start < opens or end > closes):
                    add("OUTSIDE_OPENING_HOURS",
                        f"{place.place_id} is open {place.opens}-{place.closes}, scheduled {act.start_time}-"
                        f"{act.end_time}", n)
            if len(act.notes) > MAX_NOTE_CHARS:
                add("NOTE_TOO_LONG", "note too long", n, "warning")
            if _URL.search(act.notes) or _URL.search(act.title):
                add("UNSUPPORTED_LINK", "links are not allowed in itinerary text", n)
            if _MONEY.search(act.notes) or _MONEY.search(act.title):
                add("UNSUPPORTED_PRICE_CLAIM", "prices are not allowed in itinerary text", n)
            if previous is not None:
                prev_act, _prev_start, prev_end = previous
                if start < prev_end:
                    add("OVERLAP", f"{prev_act.start_time}-{prev_act.end_time} overlaps {act.start_time}", n)
                else:
                    prev_place = known.get(prev_act.place_id) if prev_act.place_id else None
                    if place and prev_place and place.place_id != prev_place.place_id:
                        km = haversine_km(prev_place.latitude, prev_place.longitude, place.latitude, place.longitude)
                        needed = estimate_travel_minutes(km)
                        if start - prev_end < needed:
                            add("INFEASIBLE_TRAVEL",
                                f"{prev_place.place_id} -> {place.place_id} is about {km:.1f} km "
                                f"(~{needed} min) but only {start - prev_end} min are scheduled", n)
            previous = (act, start, end)
    return issues
