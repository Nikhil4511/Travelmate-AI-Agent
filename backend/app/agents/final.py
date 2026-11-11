"""Final Response Agent: assembles the validated TravelPlan JSON the frontend receives.

Deterministic on purpose. Everything in the plan is copied from validated agent outputs; the summary is a template over
those values, so the final step cannot introduce a number, price, rating or claim that no earlier step produced.
Sample data, unverified research and Critic findings are carried into `warnings` and `data_sources`, never dropped.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.agents.base import AgentResult, execute, ok
from app.agents.selection import pick_flight, pick_hotel
from app.schemas.agents import (
    BudgetPlan,
    CriticReport,
    DataSource,
    DestinationBrief,
    DiscoveryReport,
    FlightReport,
    HotelReport,
    ItineraryPlan,
    TravelPlan,
    TravelRequest,
    WeatherReport,
)
from app.schemas.provider import Provenance

AGENT = "final_response"
BOOKING_NOTICE = ("TravelMate does not book or pay for anything. Confirm prices, availability and opening hours "
                  "with the provider before you book.")


def _summary(request: TravelRequest, budget: BudgetPlan | None, demo: bool) -> str:
    who = "1 traveller" if request.travelers == 1 else f"{request.travelers} travellers"
    parts = [f"{request.nights}-night trip to {request.destination} from {request.origin} for {who}, "
             f"{request.start_date} to {request.end_date}."] if request.nights else [
        f"Trip planning for {request.destination or 'an unspecified destination'} is not complete yet."]
    if budget is not None:
        if budget.complete:
            parts.append(f"Estimated total: {budget.total} {budget.currency}.")
        else:
            parts.append(f"Partial estimate (some components missing): {budget.total} {budget.currency}.")
        if budget.over_budget:
            parts.append(f"This is {abs(budget.remaining or 0)} {budget.currency} over the stated budget.")
    if demo:
        parts.append("Flight, hotel, weather and place details are SAMPLE data, not real prices or availability.")
    return " ".join(parts)


def assemble(
    request: TravelRequest, *, destination: DestinationBrief | None, flights: FlightReport | None,
    hotels: HotelReport | None, weather: WeatherReport | None, places: DiscoveryReport | None,
    budget: BudgetPlan | None, itinerary: ItineraryPlan | None, review: CriticReport | None,
    extra_warnings: list[str], now: datetime, degraded: bool = False,
) -> TravelPlan:
    reports = {"flights": flights, "hotels": hotels, "weather": weather, "places": places}
    demo = any(r is not None and r.provenance is Provenance.DEMO for r in reports.values())

    warnings: list[str] = []

    def warn(text: str | None) -> None:
        if text and text not in warnings:
            warnings.append(text)

    for report in reports.values():
        if report is not None:
            warn(report.disclaimer)
            for note in report.notes:
                warn(note)
    if destination is not None:
        warn("Destination notes are from the AI model's general knowledge: unverified, with no sources.")
    if budget is not None:
        for note in budget.notes:
            warn(note)
    if review is not None:
        for issue in review.issues:
            if issue.severity in ("error", "warning"):
                warn(f"{issue.code}" + (f" (day {issue.day})" if issue.day else "") + f": {issue.message}")
    for text in extra_warnings:
        warn(text)
    warn(BOOKING_NOTICE)

    sources: list[DataSource] = [
        DataSource(area=area, provider=r.provider, provenance=r.provenance, attribution=getattr(r, "attribution", None))
        for area, r in reports.items() if r is not None]
    if destination is not None:
        sources.append(DataSource(area="destination_notes", provider="ai_model", provenance="model_knowledge"))

    missing_basics = not (request.destination and request.origin and request.start_date and request.end_date)
    if missing_basics:
        status = "needs_input"
    elif (not degraded and itinerary and budget and budget.complete and review and review.verdict == "approve"):
        status = "complete"
    else:
        status = "partial"

    steps: list[str] = []
    if missing_basics:
        steps.append("Answer the clarification questions so planning can continue.")
    if demo:
        steps.append("Connect live flight and hotel providers to get real prices and availability.")
    if review is not None and review.verdict != "approve":
        steps.append("Review the listed issues; the plan may need changes before you rely on it.")
    if flights is not None and not flights.booking_links:
        steps.append("No booking links were provided; search the chosen flight with the airline or a provider.")

    chosen_flight, chosen_hotel = pick_flight(flights), pick_hotel(hotels)
    return TravelPlan(
        status=status, generated_at=now, summary=_summary(request, budget, demo), request=request,
        destination=destination, flights=flights,
        selected_flight=chosen_flight.flight_number if chosen_flight else None,
        hotels=hotels, selected_hotel=chosen_hotel.name if chosen_hotel else None,
        weather=weather, places=places, budget=budget, itinerary=itinerary, review=review,
        warnings=warnings, data_sources=sources, next_steps=steps,
    )


async def run_final_agent(
    request: TravelRequest, *, destination: DestinationBrief | None = None, flights: FlightReport | None = None,
    hotels: HotelReport | None = None, weather: WeatherReport | None = None, places: DiscoveryReport | None = None,
    budget: BudgetPlan | None = None, itinerary: ItineraryPlan | None = None, review: CriticReport | None = None,
    extra_warnings: list[str] | None = None, now: datetime | None = None, degraded: bool = False,
) -> AgentResult[TravelPlan]:
    """`degraded=True` means some research step failed: the plan is delivered but can never be marked complete."""
    async def body() -> AgentResult[TravelPlan]:
        plan = assemble(request, destination=destination, flights=flights, hotels=hotels, weather=weather,
                        places=places, budget=budget, itinerary=itinerary, review=review,
                        extra_warnings=extra_warnings or [], now=now or datetime.now(UTC), degraded=degraded)
        # Round-trip through JSON: what the frontend gets is exactly what validates against the schema.
        validated = TravelPlan.model_validate_json(plan.model_dump_json())
        return ok(AGENT, validated)

    return await execute(AGENT, body)
