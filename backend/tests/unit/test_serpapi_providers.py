"""SerpApi flight and hotel providers against recorded-shape payloads (no network, no key)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import SecretStr

from app.core.config import validate_settings
from app.core.exceptions import ConfigError, ProviderAuthError, ProviderError, ProviderRateLimited, ProviderSchemaError
from app.schemas.provider import Provenance, ResultStatus
from app.schemas.travel import FlightQuery, HotelQuery
from app.services.cache import MemoryCache
from app.services.flights.airports import resolve_airport
from app.services.flights.serpapi import SerpApiFlightProvider, parse_flights
from app.services.hotels.serpapi import SerpApiHotelProvider, parse_hotels
from app.services.registry import get_flight_provider, get_hotel_provider
from app.services.serpapi import check_payload, money, safe_link
from tests.unit.test_provider_layer import make_settings

KEY = SecretStr("test-key-not-real")

FLIGHTS = {
    "best_flights": [{
        "flights": [{"airline": "IndiGo", "flight_number": "6E 123", "duration": 130,
                     "departure_airport": {"id": "DEL", "time": "2027-03-01 06:30"},
                     "arrival_airport": {"id": "BOM", "time": "2027-03-01 08:40"}}],
        "total_duration": 130, "price": 4850}],
    "other_flights": [{
        "flights": [{"airline": "Air India", "flight_number": "AI 9", "duration": 100,
                     "departure_airport": {"time": "2027-03-01 09:00"}, "arrival_airport": {"time": "2027-03-01 10:40"}},
                    {"airline": "Vistara", "flight_number": "UK 7", "duration": 90,
                     "departure_airport": {"time": "2027-03-01 12:00"}, "arrival_airport": {"time": "2027-03-01 13:30"}}],
        "total_duration": 270, "price": 5200},
        {"flights": [], "price": 100}, {"flights": [{"airline": "X"}], "price": None}]}

HOTELS = {"properties": [
    {"name": "Hotel Real", "overall_rating": 4.5, "amenities": ["Pool", "Wi-Fi", 7],
     "rate_per_night": {"extracted_lowest": 3200}, "link": "https://hotel.example/real"},
    {"name": "No Price Inn", "rate_per_night": {}},
    {"name": "Odd Link", "rate_per_night": {"extracted_display_price": 1500}, "link": "javascript:alert(1)"}]}


class FakeClient:
    def __init__(self, payload: Any = None, error: Exception | None = None) -> None:
        self.payload, self.error, self.calls = payload, error, []

    async def get_json(self, url: str, *, params: dict[str, Any] | None = None) -> Any:
        self.calls.append(params)
        if self.error:
            raise self.error
        return self.payload


FQ = FlightQuery(origin="Delhi", destination="Mumbai", depart_date=date(2027, 3, 1), adults=1, currency="INR")
HQ = HotelQuery(destination="Mumbai", check_in=date(2027, 3, 1), check_out=date(2027, 3, 3), currency="INR")


def test_airport_resolution_never_guesses():
    assert resolve_airport("Delhi") == "DEL"
    assert resolve_airport("  new delhi, India ") == "DEL"
    assert resolve_airport("bom") == "BOM"
    assert resolve_airport("Mumbai International Airport") == "BOM"
    assert resolve_airport("Atlantis") is None


def test_parse_flights_keeps_real_values_and_drops_unusable_offers():
    rows = parse_flights(FLIGHTS, FQ)
    assert [r["airline"] for r in rows] == ["IndiGo", "Air India / Vistara"]
    assert rows[0]["price"] == "4850.00" and rows[0]["stops"] == 0 and rows[1]["stops"] == 1
    assert rows[1]["minutes"] == 270 and rows[1]["arrives"] == "2027-03-01T13:30:00"


@pytest.mark.asyncio
async def test_flights_are_live_then_cached_live_and_save_quota():
    client, cache = FakeClient(FLIGHTS), MemoryCache()
    provider = SerpApiFlightProvider(client, cache, KEY)  # type: ignore[arg-type]
    first = await provider.search(FQ)
    assert first.status is ResultStatus.OK and first.provenance is Provenance.LIVE and first.is_live
    assert first.items[0].price == Decimal("4850.00") and first.items[0].currency == "INR"
    assert first.items[0].booking_url is None and first.disclaimer and first.attribution
    assert client.calls[0]["departure_id"] == "DEL" and client.calls[0]["arrival_id"] == "BOM"
    assert client.calls[0]["type"] == 2 and "return_date" not in client.calls[0]
    second = await provider.search(FQ)
    assert second.provenance is Provenance.CACHED_LIVE and len(client.calls) == 1


@pytest.mark.asyncio
async def test_return_trip_sends_type_1_and_return_date():
    client = FakeClient(FLIGHTS)
    provider = SerpApiFlightProvider(client, MemoryCache(), KEY)  # type: ignore[arg-type]
    await provider.search(FQ.model_copy(update={"return_date": date(2027, 3, 5)}))
    assert client.calls[0]["type"] == 1 and client.calls[0]["return_date"] == "2027-03-05"


@pytest.mark.asyncio
async def test_unknown_city_fails_clearly_without_calling_the_api():
    client = FakeClient(FLIGHTS)
    provider = SerpApiFlightProvider(client, MemoryCache(), KEY)  # type: ignore[arg-type]
    result = await provider.search(FQ.model_copy(update={"origin": "Atlantis"}))
    assert result.status is ResultStatus.FAILED and "airport" in (result.error or "") and not client.calls


@pytest.mark.asyncio
async def test_api_key_never_appears_in_results():
    provider = SerpApiFlightProvider(FakeClient(FLIGHTS), MemoryCache(), KEY)  # type: ignore[arg-type]
    result = await provider.search(FQ)
    assert "test-key-not-real" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_no_results_is_an_honest_empty_list_not_demo_data():
    payload = {"error": "Google Flights hasn't returned any results for this query."}
    provider = SerpApiFlightProvider(FakeClient(payload), MemoryCache(), KEY)  # type: ignore[arg-type]
    result = await provider.search(FQ)
    assert result.status is ResultStatus.OK and result.items == [] and result.provenance is Provenance.LIVE


@pytest.mark.asyncio
async def test_provider_failure_raises_and_never_falls_back_to_demo():
    provider = SerpApiFlightProvider(FakeClient(error=ProviderError()), MemoryCache(), KEY)  # type: ignore[arg-type]
    with pytest.raises(ProviderError):
        await provider.search(FQ)


def test_check_payload_maps_errors_without_echoing_upstream_text():
    assert check_payload({"best_flights": []}) is True
    with pytest.raises(ProviderAuthError):
        check_payload({"error": "Invalid API key. Your API key should be here: SECRET"})
    with pytest.raises(ProviderRateLimited):
        check_payload({"error": "Your account has run out of searches."})
    with pytest.raises(ProviderSchemaError):
        check_payload(["not", "a", "dict"])
    with pytest.raises(ProviderError) as info:
        check_payload({"error": "boom with details https://x?api_key=SECRET"})
    assert "SECRET" not in info.value.message


def test_money_and_links_are_strict():
    assert money(0) is None and money(None) is None and money(True) is None and money("abc") is None
    assert money(1234.5) == Decimal("1234.50")
    assert safe_link("https://ok.example") and safe_link("javascript:alert(1)") is None and safe_link(5) is None


def test_parse_hotels_scales_rating_and_drops_bad_rows_and_links():
    rows = parse_hotels(HOTELS)
    assert [r["name"] for r in rows] == ["Hotel Real", "Odd Link"]
    assert rows[0]["rating"] == 9.0 and rows[0]["amenities"] == ["Pool", "Wi-Fi"]
    assert rows[0]["link"] == "https://hotel.example/real" and rows[1]["link"] is None and rows[1]["rating"] is None


@pytest.mark.asyncio
async def test_hotels_are_live_with_provider_links_and_cached_after():
    client = FakeClient(HOTELS)
    provider = SerpApiHotelProvider(client, MemoryCache(), KEY)  # type: ignore[arg-type]
    first = await provider.search(HQ)
    assert first.provenance is Provenance.LIVE and first.items[0].price_per_night == Decimal("3200.00")
    assert first.items[0].booking_url == "https://hotel.example/real" and first.items[0].rating == 9.0
    assert client.calls[0]["q"] == "hotels in Mumbai" and client.calls[0]["check_in_date"] == "2027-03-01"
    assert (await provider.search(HQ)).provenance is Provenance.CACHED_LIVE and len(client.calls) == 1


def test_registry_builds_serpapi_only_with_a_key_and_still_refuses_silent_demo():
    live = make_settings(flights_provider="serpapi", hotels_provider="serpapi", serpapi_api_key="k" * 12)
    validate_settings(live)
    assert isinstance(get_flight_provider(live, FakeClient(), MemoryCache()), SerpApiFlightProvider)  # type: ignore[arg-type]
    assert isinstance(get_hotel_provider(live, FakeClient(), MemoryCache()), SerpApiHotelProvider)  # type: ignore[arg-type]
    with pytest.raises(ConfigError, match="SERPAPI_API_KEY"):
        validate_settings(make_settings(flights_provider="serpapi"))
    with pytest.raises(ConfigError, match="not implemented"):
        get_flight_provider(live)  # no client/cache: must fail loudly, never serve demo data


def test_suburbs_use_the_nearby_airport_and_airportless_towns_are_not_guessed():
    from app.services.flights.airports import resolve_airport

    assert resolve_airport("Noida, India") == "DEL" and resolve_airport("Navi Mumbai") == "BOM"
    assert resolve_airport("Etawah") is None
