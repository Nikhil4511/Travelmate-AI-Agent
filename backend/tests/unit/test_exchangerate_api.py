from decimal import Decimal

import pytest

from app.core.exceptions import ProviderError
from app.schemas.provider import Provenance
from app.services.cache import MemoryCache
from app.services.currency.base import CurrencyUnavailable, StaticRatesConverter
from app.services.currency.exchangerate_api import ExchangeRateApiConverter, FallbackConverter, parse

PAYLOAD = {"result": "success", "time_last_update_utc": "Sat, 28 Nov 2026 00:02:31 +0000",
           "rates": {"NPR": 1.6, "BDT": 1.31}}


class Client:
    def __init__(self, payload=None, fail=False):
        self.payload, self.fail, self.calls = payload, fail, 0

    async def get_json(self, url, params=None):
        self.calls += 1
        if self.fail:
            raise ProviderError()
        return self.payload


def test_parse_reads_rate_and_date() -> None:
    rate, when = parse(PAYLOAD, "NPR")
    assert rate == Decimal("1.6") and str(when) == "2026-11-28"


@pytest.mark.parametrize("bad", [{}, {"result": "error"}, {"result": "success", "rates": {}},
                                 {"result": "success", "rates": {"NPR": -1}}, {"result": "success", "rates": {"NPR": "x"}}])
def test_bad_payloads_are_unavailable_not_guessed(bad) -> None:
    with pytest.raises(CurrencyUnavailable):
        parse(bad, "NPR")


@pytest.mark.asyncio
async def test_converts_and_caches() -> None:
    client = Client(PAYLOAD)
    conv = ExchangeRateApiConverter(client, MemoryCache())
    first = await conv.convert(Decimal(1000), "INR", "NPR")
    second = await conv.convert(Decimal(1000), "INR", "NPR")
    assert first.amount == Decimal("1600.00") and first.provenance is Provenance.LIVE
    assert second.provenance is Provenance.CACHED_LIVE and client.calls == 1


@pytest.mark.asyncio
async def test_failure_without_a_saved_rate_raises() -> None:
    with pytest.raises(CurrencyUnavailable):
        await ExchangeRateApiConverter(Client(fail=True), MemoryCache()).convert(Decimal(1), "INR", "NPR")


@pytest.mark.asyncio
async def test_fallback_uses_the_second_converter_when_the_first_has_no_pair() -> None:
    first = StaticRatesConverter({})
    second = StaticRatesConverter({("INR", "NPR"): Decimal("1.6")})
    result = await FallbackConverter([first, second]).convert(Decimal(10), "INR", "NPR")
    assert result.amount == Decimal("16.00")
    with pytest.raises(CurrencyUnavailable):
        await FallbackConverter([first]).convert(Decimal(10), "INR", "NPR")
