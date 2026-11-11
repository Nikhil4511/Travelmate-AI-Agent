"""OpenStreetMap places through the Overpass API (real places, attractions, restaurants, cafes, shops, experiences).

- The destination is geocoded first; the Overpass query is built ONLY from numbers and constants (never from user text).
- Public Overpass servers are shared infrastructure: results are cached for a day, requests are bounded, and several
  community mirrors are tried in order when one is overloaded. All mirrors serve the same OSM data, so failing over
  is honest.
- Opening hours are only converted when the schedule is simple (see osm_hours); otherwise they stay unknown.
- OSM has no ratings or prices; none are shown. Visit durations are planning defaults per category, not OSM data.
- ODbL: the result carries the required attribution.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from app.core.exceptions import ProviderError, ProviderSchemaError
from app.core.logging import get_logger
from app.schemas.discovery import DiscoveryQuery, Place, PlaceCategory
from app.schemas.provider import Provenance, ProviderCapabilities, ProviderResult, ResultStatus
from app.services.cache import JsonCache
from app.services.discovery.osm_hours import parse_opening_hours
from app.services.external import ExternalApiClient
from app.services.geocoding.base import Geocoder

logger = get_logger(__name__)

DEFAULT_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
ATTRIBUTION = "Place data © OpenStreetMap contributors (ODbL)"
CACHE_TTL_SECONDS = 24 * 3600
FETCH_PER_CATEGORY = 60
QUERY_TIMEOUT_SECONDS = 25
VISIT_MINUTES = {PlaceCategory.RESTAURANT: 75, PlaceCategory.CAFE: 40, PlaceCategory.SHOPPING: 60,
                 PlaceCategory.ATTRACTION: 90, PlaceCategory.EXPERIENCE: 90}

# Overpass selectors per category. Fixed constants: nothing from a request is ever interpolated into a selector.
SELECTORS: dict[PlaceCategory, tuple[str, ...]] = {
    PlaceCategory.RESTAURANT: ('["amenity"="restaurant"]',),
    PlaceCategory.CAFE: ('["amenity"="cafe"]',),
    PlaceCategory.SHOPPING: ('["amenity"="marketplace"]', '["shop"~"^(mall|department_store|gift)$"]'),
    PlaceCategory.ATTRACTION: ('["tourism"~"^(attraction|museum|gallery|viewpoint)$"]',
                               '["historic"~"^(monument|castle|ruins|fort|archaeological_site|palace)$"]'),
    PlaceCategory.EXPERIENCE: ('["tourism"~"^(zoo|aquarium|theme_park)$"]',
                               '["leisure"~"^(park|garden|nature_reserve)$"]'),
}
_ATTRACTION_TOURISM = {"attraction", "museum", "gallery", "viewpoint"}
_ATTRACTION_HISTORIC = {"monument", "castle", "ruins", "fort", "archaeological_site", "palace"}
_EXPERIENCE_TOURISM = {"zoo", "aquarium", "theme_park"}
_EXPERIENCE_LEISURE = {"park", "garden", "nature_reserve"}
_SHOP = {"mall", "department_store", "gift"}
_SAFE_URL = re.compile(r"^https?://[^\s<>\"']{4,200}$", re.IGNORECASE)


def build_query(lat: float, lon: float, radius_m: int, categories: Sequence[PlaceCategory]) -> str:
    """One Overpass request, one limited `out` per category, so a busy category cannot crowd out the others."""
    parts = [f"[out:json][timeout:{QUERY_TIMEOUT_SECONDS}];"]
    for index, category in enumerate(categories):
        around = f"(around:{int(radius_m)},{lat:.5f},{lon:.5f})"
        body = "".join(f'nwr{selector}["name"]{around};' for selector in SELECTORS[category])
        parts.append(f"({body})->.c{index};.c{index} out center tags {FETCH_PER_CATEGORY};")
    return "".join(parts)


def classify(tags: dict[str, str]) -> PlaceCategory | None:
    if tags.get("tourism") in _ATTRACTION_TOURISM or tags.get("historic") in _ATTRACTION_HISTORIC:
        return PlaceCategory.ATTRACTION
    if tags.get("amenity") == "restaurant":
        return PlaceCategory.RESTAURANT
    if tags.get("amenity") == "cafe":
        return PlaceCategory.CAFE
    if tags.get("amenity") == "marketplace" or tags.get("shop") in _SHOP:
        return PlaceCategory.SHOPPING
    if tags.get("tourism") in _EXPERIENCE_TOURISM or tags.get("leisure") in _EXPERIENCE_LEISURE:
        return PlaceCategory.EXPERIENCE
    return None


def _richness(tags: dict[str, str]) -> int:
    """More documented = more likely a real, notable, still-existing place."""
    return sum(1 for key in ("wikidata", "wikipedia", "website", "opening_hours", "cuisine", "phone", "image")
               if key in tags) + (2 if "wikidata" in tags else 0)


def _coords(element: dict[str, Any]) -> tuple[float, float] | None:
    if "lat" in element and "lon" in element:
        return float(element["lat"]), float(element["lon"])
    centre = element.get("center")
    if isinstance(centre, dict) and "lat" in centre and "lon" in centre:
        return float(centre["lat"]), float(centre["lon"])
    return None


def parse_elements(payload: Any, provenance: Provenance, fetched_at: datetime) -> list[tuple[int, Place]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
        raise ProviderSchemaError()
    remark = str(payload.get("remark", "")).lower()
    if "runtime error" in remark or "timed out" in remark or "out of memory" in remark:
        raise ProviderError("The places service could not finish the search.")      # partial answer: try another mirror
    found: dict[str, tuple[int, Place]] = {}
    for element in payload["elements"]:
        try:
            tags = {str(k): str(v) for k, v in (element.get("tags") or {}).items()}
            name = (tags.get("name:en") or tags.get("name") or "").strip()
            category, coords = classify(tags), _coords(element)
            if not name or category is None or coords is None or len(name) > 120:
                continue
            hours = parse_opening_hours(tags.get("opening_hours"))
            website = tags.get("website") or tags.get("contact:website")
            place = Place(
                provider="openstreetmap", provenance=provenance, fetched_at=fetched_at,
                place_id=f"osm-{element['type']}-{element['id']}", name=name, category=category,
                latitude=coords[0], longitude=coords[1], opens=hours[0] if hours else None,
                closes=hours[1] if hours else None, typical_visit_minutes=VISIT_MINUTES[category], rating=None,
                url=website if website and _SAFE_URL.match(website) else None)
        except (KeyError, TypeError, ValueError):
            continue                                  # one malformed element must not discard the rest
        key = f"{category.value}|{name.casefold()}"
        score = _richness(tags)
        if key not in found or score > found[key][0]:
            found[key] = (score, place)
    return list(found.values())


class OpenStreetMapDiscoveryProvider:
    name = "openstreetmap"
    capabilities = ProviderCapabilities()

    def __init__(self, client: ExternalApiClient, geocoder: Geocoder, cache: JsonCache, *,
                 endpoints: Sequence[str] = DEFAULT_ENDPOINTS, radius_m: int = 5000) -> None:
        if not endpoints:
            raise ValueError("at least one Overpass endpoint is required")
        self._client, self._geocoder, self._cache = client, geocoder, cache
        self._endpoints, self._radius = list(endpoints), radius_m

    async def search(self, query: DiscoveryQuery) -> ProviderResult[Place]:
        place = await self._geocoder.geocode(query.destination)
        if place is None:
            return ProviderResult[Place](status=ResultStatus.FAILED, provider=self.name, provenance=Provenance.LIVE,
                                         error=f"Could not find a place called '{query.destination}'.")
        categories = sorted(set(query.categories), key=lambda c: c.value)
        key = f"osm:{place.latitude:.3f},{place.longitude:.3f}:{self._radius}:{','.join(c.value for c in categories)}"
        payload, stored_at, cached_at, stale = await self._payload(key, place.latitude, place.longitude, categories)
        provenance = Provenance.CACHED_LIVE if cached_at is not None else Provenance.LIVE
        fetched = datetime.fromtimestamp(stored_at, UTC)
        ranked = parse_elements(payload, provenance, fetched)

        items: list[Place] = []
        for category in query.categories:
            pool = sorted((p for p in ranked if p[1].category is category), key=lambda p: -p[0])
            items += [p for _, p in pool[: query.limit_per_category]]
        notes = [f"Places near {place.display_name}, within {self._radius / 1000:g} km of its centre.",
                 "Opening hours appear only where OpenStreetMap lists a simple daily schedule; other hours are "
                 "unknown. OpenStreetMap has no ratings or prices."]
        if stale:
            notes.append("The places service was unreachable; this list comes from the cache.")
        return ProviderResult[Place](
            status=ResultStatus.OK if items else ResultStatus.PARTIAL, provider=self.name, provenance=provenance,
            items=items, fetched_at=fetched, disclaimer=" ".join(notes), attribution=ATTRIBUTION)

    async def _payload(self, key: str, lat: float, lon: float,
                       categories: Sequence[PlaceCategory]) -> tuple[Any, float, float | None, bool]:
        hit = await self._cache.get(key)
        if hit is not None:
            return hit.value, hit.stored_at, hit.stored_at, False
        data = build_query(lat, lon, self._radius, categories)
        last: ProviderError | None = None
        for endpoint in self._endpoints:
            try:
                payload = await self._client.post_json(endpoint, data={"data": data})
                parse_elements(payload, Provenance.LIVE, datetime.now(UTC))      # validate before caching
            except ProviderError as exc:
                logger.warning("overpass_endpoint_failed", error_code=exc.error_code)
                last = exc
                continue
            stored = await self._cache.set(key, payload, CACHE_TTL_SECONDS)
            return payload, stored, None, False
        old = await self._cache.get(key, stale_ok=True)
        if old is not None:
            logger.warning("places_served_stale")
            return old.value, old.stored_at, old.stored_at, True
        raise last or ProviderError()
