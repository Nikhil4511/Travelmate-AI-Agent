"""Open-Meteo geocoding (https://geocoding-api.open-meteo.com/v1/search). Free for non-commercial use, no key."""

from __future__ import annotations

from typing import Any

from app.core.exceptions import ProviderSchemaError
from app.services.cache import JsonCache
from app.services.external import ExternalApiClient
from app.services.geocoding.base import GeoLocation

URL = "https://geocoding-api.open-meteo.com/v1/search"
CACHE_TTL_SECONDS = 30 * 24 * 3600     # place coordinates do not move


def normalise_query(name: str) -> str:
    return " ".join(name.split()).casefold()


class OpenMeteoGeocoder:
    name = "open_meteo_geocoding"

    def __init__(self, client: ExternalApiClient, cache: JsonCache, *, url: str = URL) -> None:
        self._client, self._cache, self._url = client, cache, url

    async def geocode(self, name: str) -> GeoLocation | None:
        key = f"geo:om:{normalise_query(name)}"
        hit = await self._cache.get(key)
        if hit is not None:
            return GeoLocation.model_validate(hit.value) if hit.value else None
        payload = await self._client.get_json(self._url, params={"name": name, "count": 1, "language": "en",
                                                                 "format": "json"})
        location = self._parse(name, payload)
        await self._cache.set(key, location.model_dump(mode="json") if location else None, CACHE_TTL_SECONDS)
        return location

    def _parse(self, query: str, payload: Any) -> GeoLocation | None:
        if not isinstance(payload, dict):
            raise ProviderSchemaError()
        results = payload.get("results")           # the key is absent when nothing matches
        if not results:
            return None
        try:
            top = results[0]
            parts = [str(top[k]) for k in ("name", "admin1", "country") if top.get(k)]
            return GeoLocation(
                query=query, display_name=", ".join(dict.fromkeys(parts)), latitude=float(top["latitude"]),
                longitude=float(top["longitude"]), country_code=top.get("country_code"), timezone=top.get("timezone"),
                provider=self.name,
            )
        except (KeyError, TypeError, ValueError, IndexError):
            raise ProviderSchemaError() from None
