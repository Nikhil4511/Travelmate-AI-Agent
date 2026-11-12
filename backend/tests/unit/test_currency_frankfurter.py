"""Frankfurter currency conversion: HTTP mocked at transport level (respx). Payloads are TEST FIXTURES shaped like the
documented v1 response (`{"base", "date", "rates": {...}}`); whether the real service still answers this way is checked by
`scripts/live_provider_check.py`."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
import respx

from app.agents.budget import run_budget_agent
from app.schemas.agents import TravelRequest
from app.schemas.provider import Provenance
from app.schemas.travel import FlightOption, HotelOption
from app.services.cache import MemoryCache
from app.services.currency.base import CurrencyUnavailable
from app.services.currency.frankfurter import URL, FrankfurterConverter
from app.services.external import ExternalApiClient

BODY = {"amount": 1.0, "base": "USD", "date": "2026-11-11", "rates": {"EUR": 0.9234}}


class Clock:
    def __init__(self) -> None:
        self.t = 1_800_000_000.0

    def __call__(self) -> float:
        return self.t


def converter(clock: Clock | None = None, retries: int = 0):
    clock = clock or Clock()

    async def no_sleep(_: float) -> None: ...

    client = ExternalApiClient("frankfurter", user_agent="test/1", max_retries=retries, sleep=no_sleep)
    return FrankfurterConverter(client, MemoryCache(clock=clock)), clock


@respx.mock
async def test_converts_with_decimal_rounding_and_reports_rate_date_and_source():
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=BODY))
    conv, _ = converter()
    result = await conv.convert(Decimal("100.00"), "USD", "EUR")
    assert result.amount == Decimal("92.34") and isinstance(result.amount, Decimal)
    assert result.rate == Decimal("0.9234") and result.rate_date == date(2026, 11, 11)
    assert result.provenance is Provenance.LIVE and "ECB" in result.source
    request = route.calls[0].request
    assert request.url.params["base"] == "USD" and request.url.params["symbols"] == "EUR"


@respx.mock
async def test_rate_is_cached_so_a_second_conversion_makes_no_request():
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=BODY))
    conv, _ = converter()
    await conv.convert(Decimal(10), "USD", "EUR")
    second = await conv.convert(Decimal(20), "USD", "EUR")
    assert route.call_count == 1 and second.provenance is Provenance.CACHED_LIVE and second.amount == Decimal("18.47")


@respx.mock
async def test_same_currency_needs_no_network():
    route = respx.get(URL).mock(return_value=httpx.Response(500))
    conv, _ = converter()
    assert (await conv.convert(Decimal("5.50"), "EUR", "EUR")).amount == Decimal("5.50")
    assert route.call_count == 0


@respx.mock
async def test_live_failure_uses_an_expired_saved_rate_and_labels_it():
    clock = Clock()
    respx.get(URL).mock(return_value=httpx.Response(200, json=BODY))
    conv, _ = converter(clock)
    await conv.convert(Decimal(1), "USD", "EUR")
    clock.t += 7 * 3600                                    # past the 6 h TTL, inside the stale grace period
    respx.get(URL).mock(return_value=httpx.Response(503))
    result = await conv.convert(Decimal("100"), "USD", "EUR")
    assert result.amount == Decimal("92.34") and result.provenance is Provenance.CACHED_LIVE
    assert result.rate_date == date(2026, 11, 11)


@respx.mock
async def test_live_failure_without_any_saved_rate_is_an_error_not_a_guess():
    respx.get(URL).mock(return_value=httpx.Response(503))
    conv, _ = converter()
    with pytest.raises(CurrencyUnavailable):
        await conv.convert(Decimal(1), "USD", "EUR")


@respx.mock
@pytest.mark.parametrize("payload", [{}, {"rates": {}}, {"rates": {"EUR": 0}}, {"rates": {"EUR": -1.2}},
                                      {"rates": {"EUR": "abc"}}, {"rates": {"EUR": True}}, {"rates": {"EUR": "NaN"}},
                                      {"rates": ["EUR"]}, [], "oops"])
async def test_malformed_or_nonsense_rates_are_rejected(payload):
    respx.get(URL).mock(return_value=httpx.Response(200, json=payload))
    conv, _ = converter()
    with pytest.raises(CurrencyUnavailable):
        await conv.convert(Decimal(1), "USD", "EUR")


@respx.mock
async def test_unsupported_currency_is_unavailable():
    respx.get(URL).mock(return_value=httpx.Response(404, json={"message": "not found"}))
    conv, _ = converter()
    with pytest.raises(CurrencyUnavailable):
        await conv.convert(Decimal(1), "USD", "ZZZ")


@respx.mock
@pytest.mark.parametrize("source,target", [("usd", "EUR"), ("US", "EUR"), ("USD", "EUR&x=1"), ("", "EUR")])
async def test_currency_codes_are_validated_before_any_request(source, target):
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=BODY))
    conv, _ = converter()
    with pytest.raises(CurrencyUnavailable):
        await conv.convert(Decimal(1), source, target)
    assert route.call_count == 0


@respx.mock
async def test_budget_converts_each_amount_once_and_states_the_rate_used():
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=BODY))
    conv, _ = converter()
    request = TravelRequest(destination="Lisbon", origin="Delhi", start_date=date(2026, 12, 1),
                            end_date=date(2026, 12, 4), travelers=2, currency="EUR")
    flight = FlightOption(provider="real", provenance=Provenance.LIVE, airline="XX", flight_number="XX1",
                          departure_at=datetime(2026, 12, 1, 8, tzinfo=UTC), arrival_at=datetime(2026, 12, 1, 20, tzinfo=UTC),
                          duration_minutes=600, stops=0, price=Decimal("100.00"), currency="USD")
    hotel = HotelOption(provider="real", provenance=Provenance.LIVE, name="Hotel", price_per_night=Decimal("50.00"),
                        currency="USD")
    result = await run_budget_agent(request, flight=flight, hotel=hotel, converter=conv)
    plan = result.data
    assert plan is not None and plan.complete and not plan.unconverted
    amounts = {line.category: line.amount for line in plan.lines}
    assert amounts["flights"] == Decimal("92.34") and amounts["accommodation"] == Decimal("138.51")   # 150 USD x 0.9234
    assert sum((line.amount for line in plan.lines), Decimal(0)) == plan.total
    assert any("0.9234" in note and "2026-11-11" in note and "ECB" in note for note in plan.notes)
    assert sum(1 for note in plan.notes if note.startswith("Converted")) == 1       # one note per pair, not per line
    assert route.call_count == 1


@respx.mock
async def test_budget_is_incomplete_not_guessed_when_no_rate_exists():
    respx.get(URL).mock(return_value=httpx.Response(503))
    conv, _ = converter()
    request = TravelRequest(destination="Lisbon", origin="Delhi", start_date=date(2026, 12, 1),
                            end_date=date(2026, 12, 4), travelers=1, currency="EUR")
    hotel = HotelOption(provider="real", provenance=Provenance.LIVE, name="Hotel", price_per_night=Decimal("50.00"),
                        currency="USD")
    plan = (await run_budget_agent(request, flight=None, hotel=hotel, converter=conv)).data
    assert plan is not None and not plan.complete and plan.unconverted == ["hotel (USD->EUR)"]
    assert all(line.category != "accommodation" for line in plan.lines)
