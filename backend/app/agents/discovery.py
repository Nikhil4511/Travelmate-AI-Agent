"""Local Discovery Agent. Places and coordinates come from the provider; nearness is computed with haversine."""

from __future__ import annotations

from app.agents.base import AgentResult, execute, failed, needs_input, ok
from app.agents.geo import haversine_km
from app.schemas.agents import DiscoveryReport, TravelRequest
from app.schemas.discovery import DiscoveryQuery, Place, PlaceCategory
from app.schemas.provider import ResultStatus
from app.services.discovery.base import DiscoveryProvider

AGENT = "local_discovery"


def nearby_places(places: list[Place], place_id: str, radius_km: float) -> list[tuple[Place, float]]:
    """Other places within `radius_km` of `place_id`, nearest first, with the distance. Unknown id -> empty."""
    origin = next((p for p in places if p.place_id == place_id), None)
    if origin is None:
        return []
    found = [(p, haversine_km(origin.latitude, origin.longitude, p.latitude, p.longitude))
             for p in places if p.place_id != place_id]
    return sorted(((p, d) for p, d in found if d <= radius_km), key=lambda pair: pair[1])


async def run_discovery_agent(
    provider: DiscoveryProvider, request: TravelRequest, *, categories: tuple[PlaceCategory, ...] | None = None,
    limit_per_category: int = 4,
) -> AgentResult[DiscoveryReport]:
    async def body() -> AgentResult[DiscoveryReport]:
        if not request.destination:
            return needs_input(AGENT, ["destination"])
        query = DiscoveryQuery(destination=request.destination, categories=categories or tuple(PlaceCategory),
                               limit_per_category=limit_per_category)
        result = await provider.search(query)
        if result.status is ResultStatus.FAILED:
            return failed(AGENT, result.error or "Place search failed.", "provider_error")
        places = list(result.items)
        by_category: dict[str, list[str]] = {}
        for place in places:
            by_category.setdefault(place.category.value, []).append(place.place_id)
        centroid = (sum(p.latitude for p in places) / len(places),
                    sum(p.longitude for p in places) / len(places)) if places else None
        notes = [] if places else ["No places were found."]
        if any(p.opens is None or p.closes is None for p in places):
            notes.append("Some places have unknown opening hours; they are not assumed.")
        report = DiscoveryReport(provider=result.provider, provenance=result.provenance, disclaimer=result.disclaimer,
                                 places=places, by_category=by_category, centroid=centroid, notes=notes,
                                 attribution=result.attribution)
        return ok(AGENT, report, warnings=[result.disclaimer] if result.disclaimer else [])

    return await execute(AGENT, body)
