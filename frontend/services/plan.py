"""Read-only view helpers over the plan JSON (`TravelPlan.model_dump(mode="json")` from the backend).

Defensive on purpose: a missing section is `None`/empty, never an exception, so a partial plan still renders.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from utils.presentation import PriceDisplay, badge_for, price_display, to_decimal

Plan = dict[str, Any]


def section(plan: Plan, name: str) -> dict[str, Any] | None:
    value = plan.get(name)
    return value if isinstance(value, dict) else None


def parse_dt(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def parse_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class FlightRow:
    airline: str
    number: str
    departs: str
    arrives: str
    duration: str
    stops: int
    price: PriceDisplay
    selected: bool
    tags: list[str]
    minutes: int = 0
    sort_price: float = 0.0           # used only for ordering; never displayed

    @property
    def price_text(self) -> str:
        return self.price.text

    @property
    def badge_kind(self) -> str:
        return self.price.badge.kind

    @property
    def badge_label(self) -> str:
        return self.price.badge.label


@dataclass(frozen=True)
class HotelRow:
    name: str
    per_night: PriceDisplay
    total: PriceDisplay
    rating: str
    amenities: list[str]
    selected: bool
    tags: list[str]
    sort_price: float = 0.0           # used only for ordering; never displayed

    @property
    def per_night_text(self) -> str:
        return self.per_night.text

    @property
    def total_text(self) -> str:
        return self.total.text

    @property
    def badge_kind(self) -> str:
        return self.total.badge.kind

    @property
    def badge_label(self) -> str:
        return self.total.badge.label


def duration_text(minutes: int) -> str:
    return f"{minutes // 60} h {minutes % 60:02d} min"


def flight_rows(plan: Plan) -> list[FlightRow]:
    report = section(plan, "flights")
    if not report:
        return []
    tags: dict[str, list[str]] = {}
    for tag, number in (report.get("highlights") or {}).items():
        tags.setdefault(str(number), []).append(str(tag).replace("_", " "))
    rows = []
    for option in report.get("options", []):
        dep, arr = parse_dt(option.get("departure_at")), parse_dt(option.get("arrival_at"))
        number = str(option.get("flight_number"))
        rows.append(FlightRow(
            airline=str(option.get("airline")), number=number,
            departs=dep.strftime("%d %b %H:%M") if dep else "-", arrives=arr.strftime("%d %b %H:%M") if arr else "-",
            duration=duration_text(int(option.get("duration_minutes", 0))), stops=int(option.get("stops", 0)),
            price=price_display(option.get("price"), str(option.get("currency")), str(option.get("provenance"))),
            selected=number == plan.get("selected_flight"), tags=tags.get(number, []),
            minutes=int(option.get("duration_minutes", 0)), sort_price=float(to_decimal(option.get("price")) or 0)))
    return rows


def hotel_rows(plan: Plan) -> list[HotelRow]:
    report = section(plan, "hotels")
    if not report:
        return []
    tags: dict[str, list[str]] = {}
    for tag, name in (report.get("highlights") or {}).items():
        tags.setdefault(str(name), []).append(str(tag).replace("_", " "))
    rows = []
    for rated in report.get("hotels", []):
        option = rated.get("option", {})
        currency, prov = str(option.get("currency")), str(option.get("provenance"))
        name = str(option.get("name"))
        rating = option.get("rating")
        rows.append(HotelRow(
            name=name, per_night=price_display(option.get("price_per_night"), currency, prov),
            total=price_display(rated.get("total_price"), currency, prov),
            rating=f"{rating:.1f} / 10" if isinstance(rating, int | float) else "No rating available",
            amenities=[str(a) for a in option.get("amenities", [])], selected=name == plan.get("selected_hotel"),
            tags=tags.get(name, []), sort_price=float(to_decimal(rated.get("total_price")) or 0)))
    return rows


def place_index(plan: Plan) -> dict[str, dict[str, Any]]:
    report = section(plan, "places") or {}
    return {str(p["place_id"]): p for p in report.get("places", []) if isinstance(p, dict) and "place_id" in p}


def itinerary_days(plan: Plan) -> list[dict[str, Any]]:
    """Days with each activity's place resolved, plus the calendar date and that day's weather when known."""
    itinerary = section(plan, "itinerary")
    if not itinerary:
        return []
    start = parse_day((plan.get("request") or {}).get("start_date"))
    places = place_index(plan)
    weather = {str(d["weather"]["day"]): d for d in (section(plan, "weather") or {}).get("days", [])}
    geography = {g["day_number"]: g for g in (section(plan, "review") or {}).get("geography", [])}
    days = []
    for day in itinerary.get("days", []):
        number = int(day.get("day_number", 0))
        when = date.fromordinal(start.toordinal() + number - 1) if start else None
        days.append({
            "number": number, "date": when, "weather": weather.get(str(when)), "geography": geography.get(number),
            "activities": [{**a, "place": places.get(str(a.get("place_id")))} for a in day.get("activities", [])]})
    return days


def budget_lines(plan: Plan) -> list[dict[str, Any]]:
    budget = section(plan, "budget")
    if not budget:
        return []
    currency = str(budget.get("currency"))
    return [{**line, "display": price_display(line.get("amount"), currency, str(line.get("provenance")))}
            for line in budget.get("lines", [])]


WEATHER_LABELS = {"forecast": "Forecast", "climate_normal": "Typical for this time of year (not a forecast)"}


def weather_days(plan: Plan) -> list[dict[str, Any]]:
    report = section(plan, "weather")
    out = []
    for item in (report or {}).get("days", []):
        w = item.get("weather", {})
        out.append({"day": parse_day(w.get("day")), "min": w.get("temp_min_c"), "max": w.get("temp_max_c"),
                    "rain": w.get("precipitation_probability_pct"), "condition": w.get("condition"),
                    "kind": WEATHER_LABELS.get(str(w.get("kind")), str(w.get("kind"))),
                    "provenance": str(w.get("provenance")), "suitable": item.get("outdoor_suitable"),
                    "reasons": item.get("reasons", [])})
    return out


def source_badges(plan: Plan) -> list[dict[str, str]]:
    out = []
    for source in plan.get("data_sources", []):
        badge = badge_for(str(source.get("provenance")))
        area = str(source.get("area")).replace("_", " ").capitalize()
        out.append({"area": area, "provider": str(source.get("provider")), "kind": badge.kind,
                    "label": badge.label, "attribution": source.get("attribution") or ""})
    return out


def agent_board(plan: Plan) -> list[dict[str, str]]:
    """One tile per pipeline step, derived from what the plan actually contains (no invented timings)."""
    prov = {s["area"]: badge_for(str(s["provenance"])) for s in plan.get("data_sources", [])}

    def tile(name: str, present: bool, area: str | None, detail: str) -> dict[str, str]:
        if not present:
            return {"name": name, "detail": "No result in this plan", "kind": "down", "label": "Missing"}
        badge = prov.get(area or "")
        return {"name": name, "detail": badge.label if badge else detail, "kind": "ok", "label": "Done"}

    review = section(plan, "review")
    return [
        tile("Coordinator", bool(plan.get("request")), None, "Understood your request"),
        tile("Destination research", bool(plan.get("destination")), "destination_notes", "Notes"),
        tile("Flights", bool(section(plan, "flights")), "flights", "Options"),
        tile("Hotels", bool(section(plan, "hotels")), "hotels", "Options"),
        tile("Weather", bool(section(plan, "weather")), "weather", "Outlook"),
        tile("Local discovery", bool(section(plan, "places")), "places", "Places"),
        tile("Budget", bool(section(plan, "budget")), None, "Totals"),
        tile("Itinerary", bool(section(plan, "itinerary")), None, "Day by day"),
        tile("Reviewer", bool(review), None, f"Verdict: {(review or {}).get('verdict', 'n/a')}"),
    ]


# ------------------------------------------------------------------ review verdict, in plain words
VERDICT_TEXT = {
    "approve": ("Approved", "The plan passed every check."),
    "revise": ("Needs changes", "Some checks failed, and the planner can fix them with another pass."),
    "blocked": ("Blocked", "The plan cannot be finished yet because something it needs is missing. Another AI pass "
                           "cannot fix this; the cause and the fix are listed below."),
}
ISSUE_HELP = {
    "NO_ITINERARY": ("There is no day-by-day plan.",
                     "The AI step that writes the itinerary failed. Check the worker window for the error "
                     "(usually the OpenAI key, model names or credit), then press Plan again."),
    "MISSING_INFO": ("A part the plan needs is missing.",
                     "Open the notes below to see which one (flights, hotels, weather, places), fix that source "
                     "and plan again."),
    "BUDGET_INCONSISTENT": ("The cost lines do not add up to the total.",
                            "This is a calculation fault, not your input. Plan again and report it if it repeats."),
    "OVER_BUDGET": ("The estimated total is higher than your budget.",
                    "Pick cheaper flights or a cheaper hotel, shorten the trip, or raise the budget."),
    "WEATHER_CONFLICT": ("Outdoor activities fall on a day with poor weather.", "Plan again, or swap those days."),
    "DEMO_DATA": ("Some data is sample data, not live.",
                  "Turn on the real providers (SerpApi keys for flights and hotels) and plan again."),
    "STALE_DATA": ("Prices are more than 24 hours old.", "Plan again to fetch fresh prices."),
    "NOT_A_FORECAST": ("Weather shows climate averages, not a forecast.",
                       "Forecasts only exist for dates within about two weeks."),
}


def review_summary(review: dict[str, Any] | None) -> dict[str, Any]:
    """Turn the Critic's report into a headline, an explanation and per-issue 'what it means / what to do'."""
    review = review or {}
    verdict = str(review.get("verdict") or "n/a")
    headline, explanation = VERDICT_TEXT.get(verdict, ("Not reviewed", "This plan has no review result."))
    items = []
    for issue in review.get("issues") or []:
        code = str(issue.get("code") or "")
        meaning, fix = ISSUE_HELP.get(code, (str(issue.get("message") or code), ""))
        items.append({"severity": str(issue.get("severity") or "info"), "code": code, "meaning": meaning,
                      "detail": str(issue.get("message") or ""), "fix": fix})
    order = {"error": 0, "warning": 1}
    items.sort(key=lambda i: order.get(i["severity"], 2))
    return {"verdict": verdict, "headline": headline, "explanation": explanation, "items": items,
            "checks": [str(c) for c in review.get("checks_run") or []]}
