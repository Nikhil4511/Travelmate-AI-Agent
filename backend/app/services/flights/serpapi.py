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
from app.services.flights.airports import nearest_airports, resolve_airport
from app.services.geocoding.base import Geocoder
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


CLASS_CODES = {"economy": 1, "premium_economy": 2, "business": 3, "first": 4}


def _cabin(segments: list[dict[str, Any]]) -> str | None:
    """The cabin Google reports for the flight. When the legs differ, the lowest one is what you can count on."""
    seen = [str(s.get("travel_class")).strip() for s in segments if s.get("travel_class")]
    if not seen:
        return None
    order = ["Economy", "Premium Economy", "Business", "First"]
    return min(seen, key=lambda c: order.index(c) if c in order else 99)


def _text(value: Any) -> str | None:
    text = str(value).strip() if value else ""
    return text[:120] or None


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
                "cabin": _cabin(segments),
                "from_airport": _text(first["departure_airport"].get("name")),
                "from_code": _text(first["departure_airport"].get("id")),
                "to_airport": _text(last["arrival_airport"].get("name")),
                "to_code": _text(last["arrival_airport"].get("id")),
            })
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ProviderSchemaError() from None
    return rows[:MAX_OPTIONS]


class SerpApiFlightProvider:
    name = "serpapi_google_flights"
    capabilities = ProviderCapabilities(has_live_prices=True)

    def __init__(self, client: ExternalApiClient, cache: JsonCache, api_key: SecretStr, *,
                 url: str = SEARCH_URL, geocoder: Geocoder | None = None) -> None:
        self._client, self._cache, self._key, self._url = client, cache, api_key, url
        self._geocoder = geocoder

    async def _candidates(self, place: str) -> list[str]:
        """Airport codes to try for a free-text place: the curated table, else the nearest airports by geocoding."""
        known = resolve_airport(place)
        if known is not None:
            return [known]
        if self._geocoder is None:
            return []
        try:
            geo = await self._geocoder.geocode(place)
        except ProviderError:
            return []
        return [code for code, _, _ in nearest_airports(geo.latitude, geo.longitude)] if geo else []

    async def search(self, query: FlightQuery) -> ProviderResult[FlightOption]:
        origins, destinations = await self._candidates(query.origin), await self._candidates(query.destination)
        if not origins or not destinations:
            missing = [p for p, c in ((query.origin, origins), (query.destination, destinations)) if not c]
            return ProviderResult[FlightOption](
                status=ResultStatus.FAILED, provider=self.name, provenance=Provenance.LIVE,
                error=f"No airport found within 250 km of {', '.join(repr(m) for m in missing)}. "
                      "Check the spelling, or enter a 3-letter airport code (for example DEL or BOM).")
        pairs = [(o, d) for o in origins for d in destinations if o != d][:3]
        if not pairs:
            return ProviderResult[FlightOption](
                status=ResultStatus.FAILED, provider=self.name, provenance=Provenance.LIVE,
                error="Origin and destination resolve to the same airport, so no flight is needed.")
        result = await self._search_pair(query, *pairs[0])
        for origin, destination in pairs[1:]:
            if result.items:
                break
            result = await self._search_pair(query, origin, destination)
        return result

    async def _search_pair(self, query: FlightQuery, origin: str, destination: str) -> ProviderResult[FlightOption]:
        key = (f"fl:serpapi:{origin}:{destination}:{query.depart_date}:{query.return_date}:"
               f"{query.adults}:{query.children}:{query.currency}:{query.travel_class}")
        hit = await self._cache.get(key)
        from_cache = hit is not None
        if hit is not None:
            rows, stored_at = hit.value, hit.stored_at
        else:
            params: dict[str, Any] = {
                "engine": "google_flights", "departure_id": origin, "arrival_id": destination,
                "outbound_date": query.depart_date.isoformat(), "type": 1 if query.return_date else 2,
                "adults": query.adults, "children": query.children, "currency": query.currency, "hl": "en",
                "travel_class": CLASS_CODES[query.travel_class],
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
            price=r["price"], currency=query.currency, booking_url=None, cabin=r.get("cabin"),
            from_airport=r.get("from_airport"), from_code=r.get("from_code"), to_airport=r.get("to_airport"),
            to_code=r.get("to_code")) for r in rows]
        return ProviderResult[FlightOption](
            status=ResultStatus.OK, provider=self.name, provenance=provenance, items=items, fetched_at=fetched,
            disclaimer=NOTE, attribution=ATTRIBUTION)
