"""Critic and Validation Agent. Deterministic, so a persuasive plan cannot argue its way past a check.

Every check returns Issues with stable codes. `revision_requests` are generated from those codes (never from model
text) and are what the workflow sends back to the Itinerary agent, up to the configured revision limit.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from app.agents.base import AgentResult, execute, ok
from app.agents.geo import haversine_km
from app.agents.itinerary_geography import geography_issues
from app.agents.itinerary_rules import check_itinerary
from app.schemas.agents import (
    BudgetPlan,
    CoordinatorOutput,
    CriticReport,
    DayGeography,
    DestinationBrief,
    DiscoveryReport,
    FlightReport,
    HotelReport,
    Issue,
    ItineraryPlan,
    TravelRequest,
    WeatherReport,
)
from app.schemas.provider import Provenance

AGENT = "critic"
STALE_AFTER = timedelta(hours=24)
MAX_SPREAD_KM = 30.0
OUTDOOR_CATEGORIES = {"attraction", "experience"}
FIXABLE_BY_REVISION = {
    "DAY_NUMBERS", "EMPTY_DAY", "TOO_MANY_ACTIVITIES", "BAD_TIME", "TIME_ORDER", "OVERLAP", "UNKNOWN_PLACE",
    "MISSING_PLACE", "OUTSIDE_OPENING_HOURS", "INFEASIBLE_TRAVEL", "UNSUPPORTED_LINK", "UNSUPPORTED_PRICE_CLAIM",
    "OVER_BUDGET", "WEATHER_CONFLICT", "DAY_TRAVEL_TOO_LONG", "ZIGZAG_ROUTE",
}
REVISION_TEXT = {  # fixed texts for codes whose generic message would be misleading
    "OVER_BUDGET": "The estimated total exceeds the budget: choose cheaper flight or hotel options.",
}


def review(
    request: TravelRequest, *, itinerary: ItineraryPlan | None, places: DiscoveryReport | None,
    budget: BudgetPlan | None, weather: WeatherReport | None, flights: FlightReport | None,
    hotels: HotelReport | None, destination: DestinationBrief | None, now: datetime,
) -> CriticReport:
    issues: list[Issue] = []
    checks: list[str] = []
    geography: list[DayGeography] = []

    def add(severity: Literal["error", "warning", "info"], code: str, message: str, day: int | None = None) -> None:
        issues.append(Issue(severity=severity, code=code, message=message, day=day))

    # 1. missing information
    checks.append("missing_information")
    for name, value in (("destination", request.destination), ("origin", request.origin),
                        ("start date", request.start_date), ("end date", request.end_date)):
        if not value:
            add("error", "MISSING_INFO", f"{name} is missing")
    for label, report in (("flights", flights), ("hotels", hotels), ("weather", weather), ("places", places)):
        if report is None:
            add("warning", "MISSING_SECTION", f"no {label} information is included")

    # 2. itinerary: conflicts, hours, ids, geography, unsupported claims
    checks.append("itinerary_rules")
    if itinerary is None:
        add("error", "NO_ITINERARY", "no itinerary was produced")
    elif request.nights is not None:
        issues.extend(check_itinerary(itinerary, places.places if places else [], request.nights + 1))

    # 3. geographic spread of what is actually scheduled
    checks.append("geographic_feasibility")
    if itinerary and places:
        by_id = {p.place_id: p for p in places.places}
        geography, geo_issues = geography_issues(itinerary.days, by_id)
        issues.extend(geo_issues)
        used = {a.place_id for d in itinerary.days for a in d.activities if a.place_id in by_id}
        pts = [(by_id[i].latitude, by_id[i].longitude) for i in used]
        if len(pts) > 1:
            lat, lon = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
            far = [i for i in used if haversine_km(lat, lon, by_id[i].latitude, by_id[i].longitude) > MAX_SPREAD_KM]
            if far:
                add("warning", "GEO_SPREAD", f"places more than {MAX_SPREAD_KM:.0f} km from the others: "
                                             f"{', '.join(sorted(far))}")

    # 4. weather against outdoor activities
    checks.append("weather_conflicts")
    if itinerary and weather and request.start_date:
        by_date = {d.weather.day: d for d in weather.days}
        by_id = {p.place_id: p for p in places.places} if places else {}
        for day in itinerary.days:
            assessment = by_date.get(request.start_date + timedelta(days=day.day_number - 1))
            if assessment and not assessment.outdoor_suitable:
                outdoor = [a for a in day.activities if a.place_id in by_id
                           and by_id[a.place_id].category.value in OUTDOOR_CATEGORIES]
                if outdoor:
                    # Against a real forecast this is an error a re-plan can fix; against climate averages it is
                    # only a caution (an average says nothing certain about that particular day).
                    severity: Literal["error", "warning"] = (
                        "error" if assessment.weather.kind == "forecast" else "warning")
                    add(severity, "WEATHER_CONFLICT",
                        f"{len(outdoor)} outdoor-type activities on a day with poor weather "
                        f"({'; '.join(assessment.reasons)})", day.day_number)

    # 5. budget consistency
    checks.append("budget_consistency")
    if budget is None:
        add("warning", "NO_BUDGET_ESTIMATE", "no cost estimate is included")
    else:
        if sum((line.amount for line in budget.lines), Decimal(0)) != budget.total:
            add("error", "BUDGET_INCONSISTENT", "budget lines do not add up to the stated total")
        if budget.over_budget:
            add("error", "OVER_BUDGET", f"estimated total {budget.total} {budget.currency} exceeds the budget "
                                        f"{budget.budget} {budget.currency}")
        if not budget.complete:
            add("warning", "BUDGET_INCOMPLETE", "the estimate does not cover every component")
        if budget.budget is None:
            add("info", "NO_BUDGET_GIVEN", "no budget was given, so affordability was not checked")

    # 6. data quality: sample data, unverified research, stale data, forecasts vs averages
    checks.append("data_quality")
    for label, report in (("flights", flights), ("hotels", hotels), ("weather", weather), ("places", places)):
        if report is not None and report.provenance is Provenance.DEMO:
            add("warning", "DEMO_DATA", f"{label} are sample data, not live information")
    if weather and weather.data_kind in ("climate_normal", "mixed"):
        add("info", "NOT_A_FORECAST", "weather shows climate averages for some or all days, not a forecast")
    if destination and destination.sources == []:
        add("info", "UNVERIFIED_RESEARCH", "destination notes have no sources")
    fetch_times = {"flights": ([o.fetched_at for o in flights.options], flights.provenance) if flights else None,
                   "hotels": ([h.option.fetched_at for h in hotels.hotels], hotels.provenance) if hotels else None}
    for label, entry in fetch_times.items():
        if entry and entry[0] and entry[1] is not Provenance.DEMO and now - min(entry[0]) > STALE_AFTER:
            add("warning", "STALE_DATA", f"{label} data is more than 24 hours old; prices may have changed")

    errors = [i for i in issues if i.severity == "error"]
    # Only problems a re-plan can fix count as "revise"; missing inputs or a missing itinerary need other action.
    verdict: Literal["approve", "revise", "blocked"]
    if not errors:
        verdict = "approve"
    elif all(i.code in FIXABLE_BY_REVISION for i in errors):
        verdict = "revise"
    else:
        verdict = "blocked"
    requests: list[str] = []
    for issue in errors:
        text = REVISION_TEXT.get(issue.code, f"Fix {issue.code}" + (f" on day {issue.day}" if issue.day else "")
                                 + f": {issue.message}")
        if text not in requests and issue.code in FIXABLE_BY_REVISION:
            requests.append(text)
    return CriticReport(verdict=verdict, issues=issues, revision_requests=requests[:12], checks_run=checks,
                        geography=geography)


async def run_critic_agent(
    request: TravelRequest | CoordinatorOutput, *, itinerary: ItineraryPlan | None,
    places: DiscoveryReport | None = None, budget: BudgetPlan | None = None, weather: WeatherReport | None = None,
    flights: FlightReport | None = None, hotels: HotelReport | None = None,
    destination: DestinationBrief | None = None, now: datetime | None = None,
) -> AgentResult[CriticReport]:
    async def body() -> AgentResult[CriticReport]:
        req = request.request if isinstance(request, CoordinatorOutput) else request
        report = review(req, itinerary=itinerary, places=places, budget=budget, weather=weather, flights=flights,
                        hotels=hotels, destination=destination, now=now or datetime.now(UTC))
        return ok(AGENT, report, warnings=[f"{i.code}: {i.message}" for i in report.issues if i.severity == "error"])

    return await execute(AGENT, body)
