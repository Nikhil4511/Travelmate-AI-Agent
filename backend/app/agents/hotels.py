"""Hotel Research Agent. Deterministic; ratings and links are reported only when the provider supplied them."""

from __future__ import annotations

from decimal import Decimal

from app.agents.base import AgentResult, execute, failed, needs_input, ok
from app.schemas.agents import HotelReport, RatedHotel, TravelRequest
from app.schemas.provider import ResultStatus
from app.schemas.travel import HotelQuery
from app.services.hotels.base import HotelProvider

AGENT = "hotel_research"


async def run_hotel_agent(
    provider: HotelProvider, request: TravelRequest, *, max_nightly: Decimal | None = None,
) -> AgentResult[HotelReport]:
    async def body() -> AgentResult[HotelReport]:
        destination, check_in, check_out = request.destination, request.start_date, request.end_date
        if not (destination and check_in and check_out):
            return needs_input(AGENT, [n for n, v in (("destination", destination), ("check-in date", check_in),
                                                      ("check-out date", check_out)) if not v])
        query = HotelQuery(destination=destination, check_in=check_in, check_out=check_out,
                           adults=request.travelers, currency=request.currency)
        result = await provider.search(query)
        if result.status is ResultStatus.FAILED:
            return failed(AGENT, result.error or "Hotel search failed.", "provider_error")

        nights = (check_out - check_in).days
        ordered = sorted(result.items, key=lambda h: (h.price_per_night, h.name))
        hotels = [
            RatedHotel(option=h, total_price=(h.price_per_night * nights).quantize(Decimal("0.01")),
                       within_limit=None if max_nightly is None else h.price_per_night <= max_nightly)
            for h in ordered
        ]
        notes: list[str] = []
        highlights: dict[str, str] = {}
        if hotels:
            highlights["cheapest"] = hotels[0].option.name
            rated = [h for h in hotels if h.option.rating is not None]
            if rated:
                highlights["highest_rated"] = max(rated, key=lambda h: h.option.rating or 0).option.name
            else:
                notes.append("No ratings are available from this provider; none are shown.")
        else:
            notes.append("The provider returned no hotels for this search.")
        if max_nightly is not None and hotels and not any(h.within_limit for h in hotels):
            notes.append(f"No option is within the nightly limit of {max_nightly} {request.currency}.")
        links = sorted({h.option.booking_url for h in hotels if h.option.booking_url})
        if hotels and not links:
            notes.append("The provider returned no booking links.")
        report = HotelReport(provider=result.provider, provenance=result.provenance, disclaimer=result.disclaimer,
                             nights=nights, hotels=hotels, highlights=highlights, booking_links=links, notes=notes)
        return ok(AGENT, report, warnings=[result.disclaimer] if result.disclaimer else [])

    return await execute(AGENT, body)
