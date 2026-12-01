"""Real places (with ratings and coordinates) from Google Maps through SerpApi.

Used first because it answers in a couple of seconds, unlike the free OpenStreetMap servers. One search per category,
run in parallel and cached for a day (a plan costs at most one search per category). Opening hours are left unknown:
Google returns them as display text, not a schedule, and unknown hours are never guessed.
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr

from app.core.exceptions import ProviderError, ProviderSchemaError
from app.core.logging import get_logger
from app.schemas.discovery import DiscoveryQuery, Place, PlaceCategory
from app.schemas.provider import Provenance, ProviderCapabilities, ProviderResult, ResultStatus
from app.services.cache import JsonCache
from app.services.external import ExternalApiClient
from app.services.serpapi import SEARCH_URL, check_payload, safe_link

logger = get_logger(__name__)

TTL_SECONDS = 24 * 3600
ATTRIBUTION = "Places, ratings and locations: Google Maps data via SerpApi"
QUERIES = {
    PlaceCategory.RESTAURANT: "best restaurants in {place}",
    PlaceCategory.CAFE: "best cafes in {place}",
    PlaceCategory.SHOPPING: "popular markets and shopping in {place}",
    PlaceCategory.ATTRACTION: "top tourist attractions in {place}",
    PlaceCategory.EXPERIENCE: "popular tours and activities in {place}",
}
VISIT_MINUTES = {PlaceCategory.RESTAURANT: 75, PlaceCategory.CAFE: 45, PlaceCategory.SHOPPING: 60,
                 PlaceCategory.ATTRACTION: 90, PlaceCategory.EXPERIENCE: 120}


def parse_places(payload: Any, category: PlaceCategory, provenance: Provenance, fetched_at: datetime,
                 limit: int) -> list[Place]:
    if not isinstance(payload, dict):
        raise ProviderSchemaError()
    results = payload.get("local_results")
    if isinstance(results, dict):              # a single-place answer comes back as an object, not a list
        results = results.get("places") or [results]
    places: list[Place] = []
    seen: set[str] = set()
    for row in results if isinstance(results, list) else []:
        try:
            name = str(row.get("title") or "").strip()
            gps = row.get("gps_coordinates") or {}
            lat, lon = float(gps["latitude"]), float(gps["longitude"])
            if not name or len(name) > 120 or name.casefold() in seen:
                continue
            # Not a security use: only a stable id for a place that has no place_id.
            fallback = hashlib.sha1(f"{name}{lat}{lon}".encode(), usedforsecurity=False).hexdigest()
            raw_id = str(row.get("place_id") or "") or fallback
            # raw_id = str(row.get("place_id") or "") or hashlib.sha1(f"{name}{lat}{lon}".encode()).hexdigest()  # noqa: S324
            rating = row.get("rating")
            score = round(float(rating) * 2, 1) if isinstance(rating, int | float) and 0 <= rating <= 5 else None
            places.append(Place(
                provider="serpapi_google_maps", provenance=provenance, fetched_at=fetched_at,
                place_id=f"gm-{raw_id[:50]}", name=name, category=category, latitude=lat, longitude=lon,
                opens=None, closes=None, typical_visit_minutes=VISIT_MINUTES[category], rating=score,
                url=safe_link(row.get("website"))))
            seen.add(name.casefold())
        except (KeyError, TypeError, ValueError, AttributeError):
            continue                          # one malformed row must not discard the rest
        if len(places) >= limit:
            break
    return places


class SerpApiMapsDiscoveryProvider:
    name = "serpapi_google_maps"
    capabilities = ProviderCapabilities(has_ratings=True)

    def __init__(self, client: ExternalApiClient, cache: JsonCache, api_key: SecretStr, *,
                 url: str = SEARCH_URL) -> None:
        self._client, self._cache, self._key, self._url = client, cache, api_key, url

    async def _category(self, query: DiscoveryQuery, category: PlaceCategory) -> tuple[list[Place], bool]:
        """(places, served from cache)."""
        key = f"gm:serpapi:{query.destination.strip().lower()}:{category.value}:{query.limit_per_category}"
        hit = await self._cache.get(key)
        if hit is not None:
            fetched = datetime.fromtimestamp(hit.stored_at, UTC)
            return parse_places(hit.value, category, Provenance.CACHED_LIVE, fetched,
                                query.limit_per_category), True
        params = {"engine": "google_maps", "type": "search", "hl": "en", "api_key": self._key.get_secret_value(),
                  "q": QUERIES[category].format(place=query.destination)}
        payload = await self._client.get_json(self._url, params=params)
        if not check_payload(payload):
            return [], False
        places = parse_places(payload, category, Provenance.LIVE, datetime.now(UTC), query.limit_per_category)
        await self._cache.set(key, payload, TTL_SECONDS)
        return places, False

    async def search(self, query: DiscoveryQuery) -> ProviderResult[Place]:
        outcomes = await asyncio.gather(*(self._category(query, c) for c in query.categories),
                                        return_exceptions=True)
        items: list[Place] = []
        errors: list[ProviderError] = []
        cached = False
        for outcome in outcomes:
            if isinstance(outcome, ProviderError):
                errors.append(outcome)
                logger.warning("maps_category_failed", error_code=outcome.error_code)
            elif isinstance(outcome, BaseException):
                raise outcome
            else:
                items += outcome[0]
                cached = cached or outcome[1]
        if not items and errors:
            raise errors[0]
        provenance = Provenance.CACHED_LIVE if cached and not errors else Provenance.LIVE
        notes = ["Places and ratings as listed on Google Maps. Opening hours are not included; check before you go."]
        if errors:
            notes.append("Some categories could not be loaded.")
        return ProviderResult[Place](
            status=ResultStatus.OK if items and not errors else ResultStatus.PARTIAL, provider=self.name,
            provenance=provenance, items=items, fetched_at=datetime.now(UTC), disclaimer=" ".join(notes),
            attribution=ATTRIBUTION)


class FallbackDiscovery:
    """Try providers in order; use the next one on an error or an empty answer."""

    capabilities = ProviderCapabilities(has_ratings=True)

    def __init__(self, providers: list[Any]) -> None:
        self._providers = providers
        self.name = "+".join(p.name for p in providers)

    async def search(self, query: DiscoveryQuery) -> ProviderResult[Place]:
        last: ProviderError | None = None
        empty: ProviderResult[Place] | None = None
        for provider in self._providers:
            try:
                result: ProviderResult[Place] = await provider.search(query)
            except ProviderError as exc:
                logger.warning("discovery_provider_failed", provider=provider.name, error_code=exc.error_code)
                last = exc
                continue
            if result.items:
                return result
            empty = result
        if empty is not None:
            return empty
        raise last or ProviderError()
