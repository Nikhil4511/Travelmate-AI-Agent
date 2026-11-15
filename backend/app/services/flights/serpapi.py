"""Real flight prices from Google Flights through SerpApi.

Honesty rules:
- Prices, airlines, times and durations are copied from the provider response. Nothing is invented or rounded away.
- Results are cached (to protect the search quota); a cached answer is labelled CACHED_LIVE with its original time.
- If the provider fails and nothing is cached, the search FAILS with a typed error. It never falls back to demo data.
- No booking link is returned: fetching one needs another paid search per flight. Booking is not offered here.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr

from app.core.exceptions import ProviderError, ProviderSchemaError
from app.core.logging import get_logger
from app.schemas.provider import Provenance, ProviderCapabilities, ProviderResult, ResultStatus
from app.schemas.travel import FlightOption, FlightQuery
from app.services.cache import JsonCache
from app.services.external import ExternalApiClient
from app.services.flights.airports import resolve_airport
from app.services.serpapi import SEARCH_URL, check_payload, money

logger = get_logger(__name__)

TTL_SECONDS = 6 * 3600
MAX_OPTIONS = 12
ATTRIBUTION = "Flight prices: Google Flights data via SerpApi"
NOTE = ("Fares change often; confirm the price with the airline before booking. "
        "For return trips Google Flights shows the round-trip fare next to the outbound flight.")


def _when(value: Any) -> datetime:
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        raise ProviderSchemaError() from None


def parse_flights(payload: Any, query: FlightQuery) -> list[dict[str, Any]]:
    """SerpApi `best_flights` + `other_flights` -> plain rows. Offers without a usable price or times are dropped."""
    rows: list[dict[str, Any]] = []
    try:
        groups = [*(payload.get("best_flights") or []), *(payload.get("other_flights") or [])]
        for offer in groups:
            segments = offer.get("flights") or []
            price = money(offer.get("price"))
            if not segments or price is None:
                continue
            first, last = segments[0], segments[-1]
            airlines = list(dict.fromkeys(str(s.get("airline", "")).strip() for s in segments if s.get("airline")))
            minutes = int(offer.get("total_duration") or sum(int(s.get("duration") or 0) for s in segments))
            if minutes <= 0 or not airlines:
                continue
            rows.append({
                "airline": " / ".join(airlines[:2]),
                "number": str(first.get("flight_number") or "").strip() or "n/a",
                "departs": _when(first["departure_airport"]["time"]).isoformat(),
                "arrives": _when(last["arrival_airport"]["time"]).isoformat(),
                "minutes": minutes, "stops": len(segments) - 1, "price": str(price),
            })
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ProviderSchemaError() from None
    return rows[:MAX_OPTIONS]


class SerpApiFlightProvider:
    name = "serpapi_google_flights"
    capabilities = ProviderCapabilities(has_live_prices=True)

    def __init__(self, client: ExternalApiClient, cache: JsonCache, api_key: SecretStr, *,
                 url: str = SEARCH_URL) -> None:
        self._client, self._cache, self._key, self._url = client, cache, api_key, url

    async def search(self, query: FlightQuery) -> ProviderResult[FlightOption]:
        origin, destination = resolve_airport(query.origin), resolve_airport(query.destination)
        missing = [p for p, code in ((query.origin, origin), (query.destination, destination)) if code is None]
        if missing or origin is None or destination is None:
            return ProviderResult[FlightOption](
                status=ResultStatus.FAILED, provider=self.name, provenance=Provenance.LIVE,
                error=f"Could not match {', '.join(repr(m) for m in missing)} to an airport. "
                      "Use a 3-letter airport code (for example DEL or BOM) as the city.")
        key = (f"fl:serpapi:{origin}:{destination}:{query.depart_date}:{query.return_date}:"
               f"{query.adults}:{query.children}:{query.currency}")
        hit = await self._cache.get(key)
        from_cache = hit is not None
        if hit is not None:
            rows, stored_at = hit.value, hit.stored_at
        else:
            params: dict[str, Any] = {
                "engine": "google_flights", "departure_id": origin, "arrival_id": destination,
                "outbound_date": query.depart_date.isoformat(), "type": 1 if query.return_date else 2,
                "adults": query.adults, "children": query.children, "currency": query.currency, "hl": "en",
                "api_key": self._key.get_secret_value()}
            if query.return_date:
                params["return_date"] = query.return_date.isoformat()
            try:
                payload = await self._client.get_json(self._url, params=params)
                rows = parse_flights(payload, query) if check_payload(payload) else []
            except ProviderError as exc:
                logger.warning("flights_provider_failed", error_code=exc.error_code)
                raise
            stored_at = await self._cache.set(key, rows, TTL_SECONDS)
        fetched = datetime.fromtimestamp(stored_at, UTC)
        provenance = Provenance.CACHED_LIVE if from_cache else Provenance.LIVE
        items = [FlightOption(
            provider=self.name, provenance=provenance, fetched_at=fetched, airline=r["airline"],
            flight_number=r["number"], departure_at=datetime.fromisoformat(r["departs"]),
            arrival_at=datetime.fromisoformat(r["arrives"]), duration_minutes=r["minutes"], stops=r["stops"],
            price=r["price"], currency=query.currency, booking_url=None) for r in rows]
        return ProviderResult[FlightOption](
            status=ResultStatus.OK, provider=self.name, provenance=provenance, items=items, fetched_at=fetched,
            disclaimer=NOTE, attribution=ATTRIBUTION)
