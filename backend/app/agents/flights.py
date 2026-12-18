"""Flight Research Agent. Deterministic: data comes from the provider, comparison is plain Python.

An LLM never sees prices it could alter, so it cannot invent or round them. Provenance and the demo disclaimer are
copied from the provider result into the report.
"""

from __future__ import annotations

from app.agents.base import AgentResult, execute, failed, needs_input, ok
from app.schemas.agents import FlightReport, TravelRequest
from app.schemas.provider import ResultStatus
from app.schemas.travel import FlightQuery
from app.services.flights.base import FlightProvider

AGENT = "flight_research"


async def run_flight_agent(provider: FlightProvider, request: TravelRequest) -> AgentResult[FlightReport]:
    async def body() -> AgentResult[FlightReport]:
        origin, destination, depart = request.origin, request.destination, request.start_date
        if not (origin and destination and depart):
            return needs_input(AGENT, [n for n, v in (("origin", origin), ("destination", destination),
                                                      ("departure date", depart)) if not v])
        query = FlightQuery(origin=origin, destination=destination, depart_date=depart,
                            return_date=request.end_date if request.trip_type == "round_trip" else None,
                            adults=request.travelers, currency=request.currency,
                            travel_class=request.travel_class)
        result = await provider.search(query)
        if result.status is ResultStatus.FAILED:
            return failed(AGENT, result.error or "Flight search failed.", "provider_error")

        options = sorted(result.items, key=lambda o: (o.price, o.duration_minutes))
        notes: list[str] = ["Layover durations are not supplied by providers; only the number of stops is compared."]
        highlights: dict[str, str] = {}
        if options:
            highlights["cheapest"] = options[0].flight_number
            highlights["fastest"] = min(options, key=lambda o: (o.duration_minutes, o.price)).flight_number
            highlights["fewest_stops"] = min(options, key=lambda o: (o.stops, o.price)).flight_number
        else:
            notes.append("The provider returned no flight options for this search.")
        currencies = {o.currency for o in options}
        priced = len(currencies) == 1 and bool(options)
        if len(currencies) > 1:
            notes.append("Options are priced in different currencies, so no price range is given.")
        links = sorted({o.booking_url for o in options if o.booking_url})
        if options and not links:
            notes.append("The provider returned no booking links.")
        report = FlightReport(
            provider=result.provider, provenance=result.provenance, disclaimer=result.disclaimer, options=options,
            highlights=highlights, airlines=sorted({o.airline for o in options}),
            price_min=options[0].price if priced else None, price_max=options[-1].price if priced else None,
            booking_links=links, notes=notes,
            trip_type="round_trip" if query.return_date else "one_way", travel_class=query.travel_class,
            travellers=query.adults + query.children, depart_date=query.depart_date, return_date=query.return_date,
        )
        return ok(AGENT, report, warnings=[result.disclaimer] if result.disclaimer else [])

    return await execute(AGENT, body)
