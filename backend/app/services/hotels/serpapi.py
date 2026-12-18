"""Real hotel prices from Google Hotels through SerpApi. Same honesty rules as the flight provider."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr

from app.core.exceptions import ProviderError, ProviderSchemaError
from app.core.logging import get_logger
from app.schemas.provider import Provenance, ProviderCapabilities, ProviderResult, ResultStatus
from app.schemas.travel import HotelOption, HotelQuery
from app.services.cache import JsonCache
from app.services.external import ExternalApiClient
from app.services.serpapi import SEARCH_URL, check_payload, money, safe_link

logger = get_logger(__name__)

TTL_SECONDS = 12 * 3600
MAX_OPTIONS = 12
ATTRIBUTION = "Hotel prices: Google Hotels data via SerpApi"
NOTE = "Nightly rates as shown by Google Hotels; taxes and fees may be extra. Confirm on the booking site."


def parse_hotels(payload: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        for prop in payload.get("properties") or []:
            name = str(prop.get("name") or "").strip()
            rate = prop.get("rate_per_night") or {}
            price = money(rate.get("extracted_lowest")) or money(rate.get("extracted_display_price"))
            if not name or price is None:
                continue
            rating = prop.get("overall_rating")
            # Google rates out of 5; the plan stores ratings out of 10.
            score = round(float(rating) * 2, 1) if isinstance(rating, int | float) and 0 <= rating <= 5 else None
            amenities = [str(a)[:40] for a in (prop.get("amenities") or []) if isinstance(a, str)][:8]
            rows.append({"name": name[:120], "price": str(price), "rating": score, "amenities": amenities,
                         "link": safe_link(prop.get("link"))})
    except (TypeError, ValueError, AttributeError):
        raise ProviderSchemaError() from None
    return rows[:MAX_OPTIONS]


class SerpApiHotelProvider:
    name = "serpapi_google_hotels"
    capabilities = ProviderCapabilities(has_live_prices=True, has_ratings=True, has_booking_links=True)

    def __init__(self, client: ExternalApiClient, cache: JsonCache, api_key: SecretStr, *,
                 url: str = SEARCH_URL) -> None:
        self._client, self._cache, self._key, self._url = client, cache, api_key, url

    async def search(self, query: HotelQuery) -> ProviderResult[HotelOption]:
        key = (f"ht:serpapi:{query.destination.lower()}:{query.check_in}:{query.check_out}:"
               f"{query.adults}:{query.children}:{query.currency}")
        hit = await self._cache.get(key)
        from_cache = hit is not None
        if hit is not None:
            rows, stored_at = hit.value, hit.stored_at
        else:
            params: dict[str, Any] = {
                "engine": "google_hotels", "q": f"hotels in {query.destination}",
                "check_in_date": query.check_in.isoformat(), "check_out_date": query.check_out.isoformat(),
                "adults": query.adults, "children": query.children, "currency": query.currency, "hl": "en",
                "api_key": self._key.get_secret_value()}
            try:
                payload = await self._client.get_json(self._url, params=params)
                rows = parse_hotels(payload) if check_payload(payload) else []
            except ProviderError as exc:
                logger.warning("hotels_provider_failed", error_code=exc.error_code)
                raise
            stored_at = await self._cache.set(key, rows, TTL_SECONDS)
        fetched = datetime.fromtimestamp(stored_at, UTC)
        provenance = Provenance.CACHED_LIVE if from_cache else Provenance.LIVE
        items = [HotelOption(
            provider=self.name, provenance=provenance, fetched_at=fetched, name=r["name"], price_per_night=r["price"],
            currency=query.currency, rating=r["rating"], amenities=r["amenities"], booking_url=r["link"])
            for r in rows]
        return ProviderResult[HotelOption](
            status=ResultStatus.OK, provider=self.name, provenance=provenance, items=items, fetched_at=fetched,
            disclaimer=NOTE, attribution=ATTRIBUTION)
