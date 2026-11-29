"""Read-only view helpers over the plan JSON (`TravelPlan.model_dump(mode="json")` from the backend).

Defensive on purpose: a missing section is `None`/empty, never an exception, so a partial plan still renders.
"""

from __future__ import annotations

import re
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

    price_note: str = ""              # for example "round trip · 2 travellers"
    cabin: str = ""                   # as the provider reported it, for example "Business"
    from_place: str = ""              # take-off airport as the provider named it, for example "Indira Gandhi ... (DEL)"
    to_place: str = ""                # landing airport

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


def airport_text(name: object, code: object) -> str:
    """"Dabolim Airport (GOI)", whichever parts the provider gave."""
    n, c = str(name or "").strip(), str(code or "").strip()
    return f"{n} ({c})" if n and c else n or c


def flight_rows(plan: Plan) -> list[FlightRow]:
    report = section(plan, "flights")
    if not report:
        return []
    tags: dict[str, list[str]] = {}
    for tag, number in (report.get("highlights") or {}).items():
        tags.setdefault(str(number), []).append(str(tag).replace("_", " "))
    summary = flight_summary(plan, []) or {}
    note = " · ".join(x for x in (summary.get("trip", "").lower(), summary.get("travellers", "")) if x)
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
            minutes=int(option.get("duration_minutes", 0)), sort_price=float(to_decimal(option.get("price")) or 0),
            price_note=note, cabin=str(option.get("cabin") or ""),
            from_place=airport_text(option.get("from_airport"), option.get("from_code")),
            to_place=airport_text(option.get("to_airport"), option.get("to_code"))))
    return rows


CABIN_LABELS = {
    "economy": "Economy", "premium_economy": "Premium economy", "business": "Business class", "first": "First class",
}


def flight_summary(plan: Plan, rows: list[FlightRow] | None = None) -> dict[str, str] | None:
    """What the flight search was for, in plain words: route, round trip or one way, number of travellers, dates."""
    report = section(plan, "flights")
    if not report or not report.get("options"):
        return None
    req = plan.get("request") or {}
    trip = {"round_trip": "Round trip", "one_way": "One way"}.get(str(report.get("trip_type")))
    people = report.get("travellers")
    out, back = parse_dt(report.get("depart_date")), parse_dt(report.get("return_date"))
    dates = ""
    if out:
        dates = out.strftime("%d %b") + (f" to {back:%d %b}" if back else "")
    rows = flight_rows(plan) if rows is None else rows
    chosen_row = next((r for r in rows if r.selected), rows[0] if rows else None)
    return {
        "route": f"{req.get('origin') or 'Your city'} to {req.get('destination') or 'destination'}",
        "from_place": chosen_row.from_place if chosen_row else "",
        "to_place": chosen_row.to_place if chosen_row else "",
        "cabin": CABIN_LABELS.get(str(report.get("travel_class")), ""),
        "trip": trip or "", "travellers": (f"{people} traveller{'s' if people != 1 else ''}" if people else ""),
        "dates": dates,
        "scope": (f"Prices are for the whole {trip.lower()} search" + (f" for {people} traveller"
                  f"{'s' if people != 1 else ''}" if people else "") + ", as quoted by the flight provider. "
                  "The final fare is confirmed when you book.") if trip else
                 "Prices are as quoted by the flight provider. The final fare is confirmed when you book.",
    }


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


_PROVIDER_BASIS = re.compile(r"^provider price for the searched party \(.*\)$")
_HOTEL_BASIS = re.compile(r"^([\d.]+) (\w+) x (\d+) nights \(.*\)$")
_MEDIAN_BASIS = re.compile(r"^Median ([\d.]+) (\w+) per person per day from (\d+) web figures x (\d+) x (\d+) days"
                           r"(?: \((.*?)\))?; estimated from public web pages, not a quote$")
_PLACEHOLDER_BASIS = re.compile(r"^PLACEHOLDER allowance ([\d.]+) (\w+) per person per day x (\d+) x (\d+) days")
_PERCENT_BASIS = re.compile(r"^(\d+)% of the lines above$")


def plain_basis(basis: str) -> str:
    """How a budget line was worked out, in everyday words and without provider names."""
    if _PROVIDER_BASIS.match(basis):
        return "Live price found today for your travellers."
    if m := _HOTEL_BASIS.match(basis):
        return f"{m.group(1)} {m.group(2)} per night for {m.group(3)} nights. Live price found today."
    if m := _MEDIAN_BASIS.match(basis):
        extra = f" ({m.group(6)})" if m.group(6) else ""
        return (f"About {m.group(1)} {m.group(2)} per person per day, a typical price from {m.group(3)} pages online, "
                f"for {m.group(4)} travellers over {m.group(5)} days{extra}. An estimate, not a quote.")
    if m := _PLACEHOLDER_BASIS.match(basis):
        return (f"No prices were found online, so this is only a rough allowance of {m.group(1)} {m.group(2)} "
                f"per person per day for {m.group(3)} travellers over {m.group(4)} days.")
    if m := _PERCENT_BASIS.match(basis):
        return f"A safety margin of {m.group(1)}% on top of the costs above, for things you did not plan."
    return basis


def budget_lines(plan: Plan) -> list[dict[str, Any]]:
    budget = section(plan, "budget")
    if not budget:
        return []
    currency = str(budget.get("currency"))
    return [{**line, "display": price_display(line.get("amount"), currency, str(line.get("provenance"))),
             "plain": plain_basis(str(line.get("basis") or ""))} for line in budget.get("lines", [])]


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


def source_lines(plan: Plan) -> list[dict[str, str]]:
    """Where each part of the plan came from, for the quiet 'Source from' block. Attribution text wins over the raw
    provider id because some licences (Open-Meteo, OpenStreetMap) require it to be shown."""
    out = []
    for src in source_badges(plan):
        text = src["attribution"] or src["provider"].replace("_", " ")
        out.append({"area": src["area"], "text": f"{text} ({src['label'].lower()})"})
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
    "DAY_TRAVEL_TOO_LONG": ("One day has too much travelling between stops.",
                            "Move some places to another day, or pick places closer together, then plan again."),
    "HEAVY_TRAVEL_DAY": ("One day involves a lot of travelling.", "Fine if you like a full day; otherwise plan again."),
    "ZIGZAG_ROUTE": ("The route on one day goes back and forth.",
                     "Visiting the stops in the order shown below saves distance. Plan again to get a tidier route."),
    "GEO_SPREAD": ("Some places are far from the rest of the trip.",
                   "They may need a separate day trip. Remove them or plan again."),
    "NO_BUDGET_GIVEN": ("You did not set a budget, so cost was not compared.",
                        "Add a budget to the trip if you want the plan checked against it."),
    "UNVERIFIED_RESEARCH": ("The destination notes have no web sources yet.",
                            "They are the assistant's general knowledge. Check key facts before you travel."),
    "NOT_A_FORECAST": ("Weather shows climate averages, not a forecast.",
                       "Forecasts only exist for dates within about two weeks."),
}


_GENERIC_CODES = {"NO_BUDGET_GIVEN", "UNVERIFIED_RESEARCH", "NOT_A_FORECAST", "STALE_DATA", "DEMO_DATA"}
_PLACE_ID = re.compile(r"\bgm-[A-Za-z0-9_-]+|\bosm-[a-z]+-\d+|\bdemo-[a-z0-9-]+")


def readable(text: str, places: dict[str, dict[str, Any]]) -> str:
    """Replace internal place ids with the place names so notes read like a person wrote them."""
    return _PLACE_ID.sub(lambda m: str((places.get(m.group(0)) or {}).get("name") or "a nearby place"), text)


def _hours(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{h} h {m} min" if h and m else (f"{h} h" if h else f"{m} min")


def plain_detail(code: str, message: str, places: dict[str, dict[str, Any]]) -> str:
    """Say what a check found in everyday words. Falls back to the original sentence."""
    text = readable(message, places)
    if m := re.search(r"about (\d+) min of travel", text):
        return f"You spend about {_hours(int(m.group(1)))} travelling between stops on this day."
    if m := re.search(r"covers ([\d.]+) km but ([\d.]+) km is enough; visiting in the order (.+) avoids backtracking",
                      text):
        return (f"The route is {m.group(1)} km, but it could be only {m.group(2)} km. "
                f"A better order: {m.group(3).replace(' -> ', ' → ')}.")
    if m := re.search(r"more than (\d+) km from the others: (.+)$", text):
        names = [n.strip() for n in m.group(2).split(",")]
        joined = " and ".join(names) if len(names) <= 2 else ", ".join(names[:-1]) + " and " + names[-1]
        return f"{joined} {'is' if len(names) == 1 else 'are'} more than {m.group(1)} km from the other places."
    return text


def review_summary(review: dict[str, Any] | None, plan: Plan | None = None) -> dict[str, Any]:
    """Turn the Critic's report into a headline, an explanation and per-issue 'what it means / what to do'."""
    review = review or {}
    verdict = str(review.get("verdict") or "n/a")
    headline, explanation = VERDICT_TEXT.get(verdict, ("Not reviewed", "This plan has no review result."))
    notes = [i for i in review.get("issues") or [] if str(i.get("severity")) in ("warning", "info")]
    if verdict == "approve" and notes:
        headline = "Approved, with a few tips"
        explanation = ("The plan passed every required check. The notes below are tips to make the trip smoother, "
                       "not problems.")
    items = []
    places = place_index(plan) if plan else {}
    for issue in review.get("issues") or []:
        code = str(issue.get("code") or "")
        message = plain_detail(code, str(issue.get("message") or ""), places)
        day = issue.get("day")
        meaning, fix = ISSUE_HELP.get(code, (message or code, ""))
        detail = "" if meaning == message or code in _GENERIC_CODES else (f"Day {day}: " if day else "") + message
        items.append({"severity": str(issue.get("severity") or "info"), "code": code, "meaning": meaning,
                      "detail": detail, "fix": fix})
    order = {"error": 0, "warning": 1}
    items.sort(key=lambda i: order.get(i["severity"], 2))
    return {"verdict": verdict, "headline": headline, "explanation": explanation, "items": items,
            "checks": [str(c) for c in review.get("checks_run") or []]}


CATEGORY_TITLES = {"flights": ("Flights", "plane"), "hotel": ("Hotel stay", "bed"), "hotels": ("Hotel stay", "bed"),
                   "food": ("Food", "fork"), "activities": ("Activities and tickets", "ticket"),
                   "local_transport": ("Getting around", "bus"), "transport": ("Getting around", "bus"),
                   "contingency": ("Safety margin", "umbrella")}


def category_title(category: str, fallback: str) -> tuple[str, str, str]:
    """(title, icon, subtitle) for a budget line: a plain category name, with the specific item as the subtitle."""
    title, icon = CATEGORY_TITLES.get(category, (fallback, "wallet"))
    return title, icon, ("" if fallback == title else fallback)
