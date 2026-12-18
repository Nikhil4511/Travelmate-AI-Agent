from datetime import date
from decimal import Decimal

import pytest

from app.agents.base import AgentStatus, execute, ok
from app.agents.geo import estimate_travel_minutes, haversine_km
from app.core.exceptions import ProviderTimeout
from app.schemas.discovery import DiscoveryQuery, Place, PlaceCategory
from app.schemas.provider import Provenance
from app.schemas.weather import DailyWeather, WeatherQuery
from app.services.currency.base import CurrencyUnavailable, IdentityConverter, StaticRatesConverter
from app.services.discovery.demo import DemoDiscoveryProvider
from app.services.weather.demo import DemoWeatherProvider


def test_haversine_known_distances():
    assert haversine_km(0, 0, 0, 0) == 0
    assert haversine_km(48.8566, 2.3522, 51.5074, -0.1278) == pytest.approx(343.5, abs=3)   # Paris-London


@pytest.mark.parametrize("km,low,high", [(0.2, 1, 5), (1.0, 10, 20), (5.0, 25, 40)])
def test_travel_time_estimate_is_conservative_and_monotonic(km, low, high):
    assert low <= estimate_travel_minutes(km) <= high
    assert estimate_travel_minutes(km) <= estimate_travel_minutes(km + 1)


async def test_demo_weather_is_labelled_deterministic_and_never_a_forecast():
    q = WeatherQuery(destination="Lisbon", start_date=date(2027, 3, 1), end_date=date(2027, 3, 4))
    a, b = await DemoWeatherProvider().forecast(q), await DemoWeatherProvider().forecast(q)
    def stable(res):
        return [i.model_dump(exclude={"fetched_at"}) for i in res.items]

    assert stable(a) == stable(b)
    assert len(a.items) == 4 and a.provenance is Provenance.DEMO and a.disclaimer
    assert all(i.kind == "climate_normal" and i.provenance is Provenance.DEMO for i in a.items)


def test_weather_query_and_values_are_validated():
    with pytest.raises(ValueError):
        WeatherQuery(destination="Lisbon", start_date=date(2027, 3, 5), end_date=date(2027, 3, 1))
    with pytest.raises(ValueError):
        WeatherQuery(destination="Lisbon", start_date=date(2027, 3, 1), end_date=date(2027, 7, 1))
    with pytest.raises(ValueError):
        DailyWeather(provider="x", provenance=Provenance.DEMO, day=date(2027, 3, 1), temp_min_c=10, temp_max_c=5,
                     condition="c", kind="forecast")


async def test_demo_discovery_has_labelled_places_with_hours_and_no_ratings_or_links():
    res = await DemoDiscoveryProvider().search(DiscoveryQuery(destination="Lisbon", limit_per_category=2))
    assert len(res.items) == 10 and res.provenance is Provenance.DEMO and res.disclaimer
    assert len({p.place_id for p in res.items}) == 10
    assert all(p.rating is None and p.url is None and "(sample)" in p.name for p in res.items)
    assert {p.category for p in res.items} == set(PlaceCategory)
    again = await DemoDiscoveryProvider().search(DiscoveryQuery(destination="Lisbon", limit_per_category=2))
    assert [p.latitude for p in again.items] == [p.latitude for p in res.items]


def test_place_rejects_bad_times_and_coordinates():
    base = dict(provider="x", provenance=Provenance.DEMO, place_id="p", name="n", category=PlaceCategory.CAFE)
    with pytest.raises(ValueError):
        Place(**base, latitude=1, longitude=1, opens="25:00")
    with pytest.raises(ValueError):
        Place(**base, latitude=91, longitude=1)


async def test_identity_converter_refuses_cross_currency_instead_of_guessing():
    conv = IdentityConverter()
    assert (await conv.convert(Decimal("10.00"), "EUR", "EUR")).amount == Decimal("10.00")
    with pytest.raises(CurrencyUnavailable):
        await conv.convert(Decimal("10"), "EUR", "USD")


async def test_static_converter_uses_decimal_and_labels_provenance():
    conv = StaticRatesConverter({("EUR", "USD"): Decimal("1.10")})
    result = await conv.convert(Decimal("100"), "EUR", "USD")
    assert result.amount == Decimal("110.00") and result.provenance is Provenance.DEMO
    with pytest.raises(CurrencyUnavailable):
        await conv.convert(Decimal("1"), "USD", "JPY")


async def test_execute_turns_expected_failures_into_failed_results_but_not_bugs():
    async def provider_down():
        raise ProviderTimeout()

    failed = await execute("x", provider_down)
    assert failed.run.status is AgentStatus.FAILED and failed.run.error_code == "provider_timeout"
    assert failed.error == ProviderTimeout.default_message and failed.data is None

    async def bug():
        raise KeyError("bug")

    with pytest.raises(KeyError):
        await execute("x", bug)

    async def fine():
        return ok("x", {"a": 1}, warnings=["w"])

    good = await execute("x", fine)
    assert good.ok and good.data == {"a": 1} and good.warnings == ["w"] and good.run.duration_ms >= 0
