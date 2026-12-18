"""OSM Nominatim geocoding. Usage policy: identify the application in the User-Agent, at most 1 request/second, cache
results, no bulk use. The shared client enforces the spacing; the cache makes repeated names free."""

from __future__ import annotations

from typing import Any

from app.core.exceptions import ProviderSchemaError
from app.services.cache import JsonCache
from app.services.external import ExternalApiClient
from app.services.geocoding.base import GeoLocation
from app.services.geocoding.open_meteo import CACHE_TTL_SECONDS, normalise_query

URL = "https://nominatim.openstreetmap.org/search"


class NominatimGeocoder:
    name = "nominatim"

    def __init__(self, client: ExternalApiClient, cache: JsonCache, *, url: str = URL) -> None:
        self._client, self._cache, self._url = client, cache, url

    async def geocode(self, name: str) -> GeoLocation | None:
        key = f"geo:nom:{normalise_query(name)}"
        hit = await self._cache.get(key)
        if hit is not None:
            return GeoLocation.model_validate(hit.value) if hit.value else None
        payload = await self._client.get_json(self._url, params={"q": name, "format": "jsonv2", "limit": 1})
        location = self._parse(name, payload)
        await self._cache.set(key, location.model_dump(mode="json") if location else None, CACHE_TTL_SECONDS)
        return location

    def _parse(self, query: str, payload: Any) -> GeoLocation | None:
        if not isinstance(payload, list):
            raise ProviderSchemaError()
        if not payload:
            return None
        try:
            top = payload[0]
            bbox = top.get("boundingbox")                       # [south, north, west, east] as strings
            box = (float(bbox[0]), float(bbox[2]), float(bbox[1]), float(bbox[3])) if bbox else None
            return GeoLocation(query=query, display_name=str(top["display_name"]), latitude=float(top["lat"]),
                               longitude=float(top["lon"]), provider=self.name, bbox=box)
        except (KeyError, TypeError, ValueError, IndexError):
            raise ProviderSchemaError() from None
