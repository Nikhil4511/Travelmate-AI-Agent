"""Open-Meteo weather and the geocoders, with the HTTP layer mocked at transport level (respx).

The payloads below are TEST FIXTURES shaped like the documented Open-Meteo responses (`daily` arrays keyed by variable).
They exist only in tests; production code never contains canned responses. Whether the REAL service still answers in this
shape is checked by `scripts/live_provider_check.py`, which needs internet access.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx

from app.agents.weather import run_weather_agent
from app.core.exceptions import ProviderError, ProviderSchemaError
from app.schemas.agents import TravelRequest
from app.schemas.provider import Provenance, ProviderResult, ResultStatus
from app.schemas.weather import DailyWeather, WeatherQuery
from app.services.cache import MemoryCache
from app.services.external import ExternalApiClient
from app.services.geocoding.base import GeoLocation
from app.services.geocoding.chain import ChainedGeocoder
from app.services.geocoding.nominatim import NominatimGeocoder
from app.services.geocoding.open_meteo import OpenMeteoGeocoder
from app.services.weather.open_meteo import (
    ARCHIVE_URL,
    FORECAST_URL,
    OpenMeteoWeatherProvider,
    compute_normals,
    describe,
    parse_forecast,
)

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)
TODAY = date(2026, 11, 11)
LISBON = GeoLocation(query="Lisbon", display_name="Lisbon, Lisbon, Portugal", latitude=38.72, longitude=-9.13,
                     country_code="PT", timezone="Europe/Lisbon", provider="fake")


class FakeGeocoder:
    name = "fake"

    def __init__(self, location: GeoLocation | None = LISBON, error: ProviderError | None = None) -> None:
        self.location, self.error, self.calls = location, error, 0

    async def geocode(self, name: str) -> GeoLocation | None:
        self.calls += 1
        if self.error:
            raise self.error
        return self.location


class Clock:
    """One fake time for the provider AND the cache, so ages are exact."""

    def __init__(self) -> None:
        self.t = NOW.timestamp()

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.t, UTC)


def rig(geocoder=None, clock: Clock | None = None):
    clock = clock or Clock()
    cache = MemoryCache(clock=lambda: clock.t)

    async def no_sleep(_: float) -> None:
        return None

    client = ExternalApiClient("weather", user_agent="test", sleep=no_sleep, max_retries=1)
    provider = OpenMeteoWeatherProvider(client, geocoder or FakeGeocoder(), cache, clock=clock.now)
    return provider, cache, clock


def daterange(start: str, end: str) -> list[date]:
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


def forecast_response(request: httpx.Request, *, tmax=22.4, tmin=13.1, prob=15, code=2, null_day: str | None = None):
    q = request.url.params
    days = daterange(q["start_date"], q["end_date"])
    iso = [d.isoformat() for d in days]
    return httpx.Response(200, json={
        "latitude": 38.72, "longitude": -9.13, "timezone": "Europe/Lisbon", "utc_offset_seconds": 0,
        "daily_units": {"time": "iso8601", "temperature_2m_max": "°C"},
        "daily": {"time": iso, "weather_code": [code] * len(iso),
                  "temperature_2m_max": [None if d == null_day else tmax for d in iso],
                  "temperature_2m_min": [None if d == null_day else tmin for d in iso],
                  "precipitation_probability_max": [prob] * len(iso)}})


def archive_response(request: httpx.Request, *, tmax=20.0, tmin=12.0, rain=0.0):
    q = request.url.params
    iso = [d.isoformat() for d in daterange(q["start_date"], q["end_date"])]
    rains = rain if isinstance(rain, list) else [rain] * len(iso)
    return httpx.Response(200, json={"daily": {"time": iso, "temperature_2m_max": [tmax] * len(iso),
                                               "temperature_2m_min": [tmin] * len(iso),
                                               "precipitation_sum": rains[: len(iso)] + [0.0] * (len(iso) - len(rains))}})


def q(start: str, end: str) -> WeatherQuery:
    return WeatherQuery(destination="Lisbon", start_date=date.fromisoformat(start), end_date=date.fromisoformat(end))


# ------------------------------------------------------------------ forecasts
@respx.mock
async def test_forecast_days_are_live_forecasts_with_attribution_and_resolved_location():
    route = respx.get(FORECAST_URL).mock(side_effect=forecast_response)
    provider, _, _ = rig()
    result = await provider.forecast(q("2026-11-14", "2026-11-16"))

    assert result.status is ResultStatus.OK and result.provenance is Provenance.LIVE and result.is_live
    assert [d.kind for d in result.items] == ["forecast"] * 3
    assert all(d.provenance is Provenance.LIVE and d.provider == "open_meteo" for d in result.items)
    first = result.items[0]
    assert (first.day, first.temp_max_c, first.temp_min_c, first.precipitation_probability_pct) == (
        date(2026, 11, 14), 22.4, 13.1, 15)
    assert first.condition == "partly cloudy"
    assert "Open-Meteo" in (result.attribution or "") and "CC BY" in result.attribution
    assert "Lisbon, Lisbon, Portugal" in (result.disclaimer or "")      # the user can spot a wrongly matched city
    params = route.calls.last.request.url.params
    assert params["timezone"] == "auto" and params["start_date"] == "2026-11-14" and params["end_date"] == "2026-11-16"


@respx.mock
async def test_second_identical_request_is_served_from_cache_and_labelled_cached_live():
    route = respx.get(FORECAST_URL).mock(side_effect=forecast_response)
    provider, _, clock = rig()
    first = await provider.forecast(q("2026-11-14", "2026-11-15"))
    clock.t += 600
    second = await provider.forecast(q("2026-11-14", "2026-11-15"))

    assert route.call_count == 1
    assert second.provenance is Provenance.CACHED_LIVE and second.is_live
    assert all(d.provenance is Provenance.CACHED_LIVE for d in second.items)
    assert second.items[0].fetched_at == first.items[0].fetched_at      # the ORIGINAL fetch time, not "now"
    assert second.items[0].temp_max_c == first.items[0].temp_max_c


@respx.mock
async def test_days_without_temperatures_are_dropped_not_invented():
    respx.get(FORECAST_URL).mock(side_effect=lambda r: forecast_response(r, null_day="2026-11-15"))
    provider, _, _ = rig()
    result = await provider.forecast(q("2026-11-14", "2026-11-16"))
    assert [d.day.isoformat() for d in result.items] == ["2026-11-14", "2026-11-16"]


@respx.mock
async def test_missing_probability_is_unknown_not_zero():
    def response(request):
        body = forecast_response(request).json()
        body["daily"].pop("precipitation_probability_max")
        return httpx.Response(200, json=body)

    respx.get(FORECAST_URL).mock(side_effect=response)
    provider, _, _ = rig()
    result = await provider.forecast(q("2026-11-14", "2026-11-14"))
    assert result.items[0].precipitation_probability_pct is None


@respx.mock
async def test_upstream_outage_serves_the_stale_forecast_labelled_cached_with_its_age():
    ok = respx.get(FORECAST_URL).mock(side_effect=forecast_response)
    provider, _, clock = rig()
    await provider.forecast(q("2026-11-14", "2026-11-15"))
    clock.t += 3 * 3600                                                # past the 30 min TTL
    ok.mock(side_effect=None, return_value=httpx.Response(503))
    result = await provider.forecast(q("2026-11-14", "2026-11-15"))

    assert result.provenance is Provenance.CACHED_LIVE
    assert "unreachable" in result.disclaimer and "3 h old" in result.disclaimer
    assert result.items[0].fetched_at == NOW                           # still shows when it was really fetched


@respx.mock
async def test_upstream_outage_without_a_cache_fails_with_a_typed_error_and_never_falls_back_to_demo():
    respx.get(FORECAST_URL).respond(503)
    provider, _, _ = rig()
    with pytest.raises(ProviderError) as exc:
        await provider.forecast(q("2026-11-14", "2026-11-15"))
    assert exc.value.error_code == "provider_error"


@respx.mock
async def test_unexpected_response_shape_is_a_schema_error_and_is_not_cached():
    route = respx.get(FORECAST_URL).respond(200, json={"unexpected": True})
    provider, cache, _ = rig()
    with pytest.raises(ProviderSchemaError):
        await provider.forecast(q("2026-11-14", "2026-11-15"))
    with pytest.raises(ProviderSchemaError):
        await provider.forecast(q("2026-11-14", "2026-11-15"))
    assert route.call_count == 2                                       # the bad answer was not remembered


@respx.mock
async def test_unknown_destination_fails_cleanly_without_calling_the_weather_api():
    route = respx.get(FORECAST_URL).mock(side_effect=forecast_response)
    provider, _, _ = rig(FakeGeocoder(location=None))
    result = await provider.forecast(WeatherQuery(destination="Nowhereville", start_date=TODAY, end_date=TODAY))
    assert result.status is ResultStatus.FAILED and "Nowhereville" in result.error
    assert route.call_count == 0


@respx.mock
async def test_geocoder_outage_propagates_as_a_provider_error():
    provider, _, _ = rig(FakeGeocoder(error=ProviderError()))
    with pytest.raises(ProviderError):
        await provider.forecast(q("2026-11-14", "2026-11-15"))


# ------------------------------------------------------------------ climate averages (beyond the forecast horizon)
@respx.mock
async def test_dates_beyond_the_horizon_are_climate_averages_not_forecasts():
    fc = respx.get(FORECAST_URL).mock(side_effect=forecast_response)
    arc = respx.get(ARCHIVE_URL).mock(side_effect=archive_response)
    provider, _, _ = rig()
    result = await provider.forecast(q("2027-01-10", "2027-01-12"))

    assert fc.call_count == 0                                          # a forecast was never requested for these days
    assert arc.call_count == 5                                         # five past years
    years = sorted(int(c.request.url.params["start_date"][:4]) for c in arc.calls)
    assert years == [2021, 2022, 2023, 2024, 2025]
    assert all(d.kind == "climate_normal" and d.provenance is Provenance.ESTIMATED for d in result.items)
    assert result.provenance is Provenance.ESTIMATED and not result.is_live
    assert "not forecasts" in result.disclaimer
    day = result.items[0]
    assert (day.temp_max_c, day.temp_min_c, day.precipitation_probability_pct) == (20.0, 12.0, 0)
    assert day.condition == "climate average: mostly dry"


@respx.mock
async def test_a_range_crossing_the_horizon_is_mixed_and_each_day_is_labelled_by_what_it_is():
    respx.get(FORECAST_URL).mock(side_effect=forecast_response)
    respx.get(ARCHIVE_URL).mock(side_effect=archive_response)
    provider, _, _ = rig()
    result = await provider.forecast(q("2026-11-25", "2026-11-28"))      # horizon ends 2026-11-26

    kinds = {d.day.isoformat(): (d.kind, d.provenance) for d in result.items}
    assert kinds["2026-11-25"] == ("forecast", Provenance.LIVE) and kinds["2026-11-26"] == ("forecast", Provenance.LIVE)
    assert kinds["2026-11-27"] == ("climate_normal", Provenance.ESTIMATED)
    assert result.provenance is Provenance.LIVE                          # it contains real forecast days
    assert "not forecasts" in result.disclaimer


@respx.mock
async def test_climate_average_pools_neighbouring_days_and_reports_rain_frequency():
    # one wet day in three (5 mm): pooled over +-3 days the wet share is 2/7 or 3/7 -> "occasional showers"
    respx.get(ARCHIVE_URL).mock(side_effect=lambda r: archive_response(r, rain=[5.0, 0.0, 0.0] * 20))
    provider, _, _ = rig()
    result = await provider.forecast(q("2027-03-10", "2027-03-10"))
    day = result.items[0]
    assert 25 <= day.precipitation_probability_pct < 55 and day.condition == "climate average: occasional showers"


@respx.mock
async def test_climate_average_failure_gives_partial_forecast_only_not_made_up_numbers():
    respx.get(FORECAST_URL).mock(side_effect=forecast_response)
    respx.get(ARCHIVE_URL).respond(503)
    provider, _, _ = rig()
    result = await provider.forecast(q("2026-11-25", "2026-11-28"))
    assert result.status is ResultStatus.PARTIAL
    assert [d.day.isoformat() for d in result.items] == ["2026-11-25", "2026-11-26"]
    assert "could not be loaded" in result.disclaimer


@respx.mock
async def test_no_data_at_all_is_an_error_not_an_empty_success():
    respx.get(ARCHIVE_URL).respond(503)
    provider, _, _ = rig()
    with pytest.raises(ProviderError):
        await provider.forecast(q("2027-01-10", "2027-01-12"))


def test_compute_normals_handles_leap_day_and_requires_samples():
    history = {date(2025, 2, 28): (10.0, 18.0, 0.0), date(2025, 2, 27): (8.0, 16.0, 3.0)}
    rows = compute_normals(history, [date(2028, 2, 29)], base_year=2028, years=[2025])   # 29 Feb -> 28 Feb of 2025
    assert rows[0]["max"] == 17.0 and rows[0]["min"] == 9.0 and rows[0]["prob"] == 50 and rows[0]["samples"] == 2
    assert compute_normals({}, [date(2027, 1, 1)], base_year=2027, years=[2025]) == []   # no data -> no invented row


def test_weather_codes_are_described_and_unknown_codes_are_honest():
    assert describe(0) == "clear sky" and describe(95) == "thunderstorm" and describe(63) == "rain"
    assert describe(1234) == "unknown conditions" and describe(None) == "unknown conditions"


def test_parse_forecast_rejects_garbage():
    with pytest.raises(ProviderSchemaError):
        parse_forecast({"daily": {"time": ["2026-11-14"]}})
    with pytest.raises(ProviderSchemaError):
        parse_forecast([])


@respx.mock
async def test_weather_agent_uses_the_real_provider_and_reports_mixed_data_honestly():
    respx.get(FORECAST_URL).mock(side_effect=lambda r: forecast_response(r, prob=80, code=63))
    respx.get(ARCHIVE_URL).mock(side_effect=archive_response)
    provider, _, _ = rig()
    request = TravelRequest(destination="Lisbon", origin="Delhi", start_date=date(2026, 11, 25),
                            end_date=date(2026, 11, 28))
    result = await run_weather_agent(provider, request)

    assert result.ok and result.data.data_kind == "mixed" and result.data.provenance is Provenance.LIVE
    assert result.data.attribution and "Open-Meteo" in result.data.attribution
    assert any("NOT a forecast" in n for n in result.data.notes)
    wet, dry = result.data.days[0], result.data.days[-1]
    assert wet.weather.kind == "forecast" and not wet.outdoor_suitable        # 80% + "rain" is flagged
    assert dry.weather.kind == "climate_normal" and dry.outdoor_suitable


def test_a_live_result_may_contain_estimated_items_but_never_demo_or_a_wrong_label():
    def day(prov: Provenance, kind="forecast") -> DailyWeather:
        return DailyWeather(provider="p", provenance=prov, day=TODAY, temp_min_c=1, temp_max_c=2, condition="x", kind=kind)

    ProviderResult[DailyWeather](status=ResultStatus.OK, provider="p", provenance=Provenance.LIVE,
                                 items=[day(Provenance.LIVE), day(Provenance.ESTIMATED, "climate_normal")])
    for bad in (Provenance.DEMO, Provenance.CACHED_LIVE):
        with pytest.raises(ValueError):
            ProviderResult[DailyWeather](status=ResultStatus.OK, provider="p", provenance=Provenance.LIVE, items=[day(bad)])
    with pytest.raises(ValueError):                                      # DEMO can never be mixed with estimated items
        ProviderResult[DailyWeather](status=ResultStatus.OK, provider="p", provenance=Provenance.DEMO,
                                     items=[day(Provenance.ESTIMATED)], disclaimer="sample")


# ------------------------------------------------------------------ geocoders
GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
NOM_URL = "https://nominatim.openstreetmap.org/search"


def client(name="geo") -> ExternalApiClient:
    async def no_sleep(_: float) -> None:
        return None

    return ExternalApiClient(name, user_agent="test", sleep=no_sleep, max_retries=0)


@respx.mock
async def test_open_meteo_geocoder_parses_the_best_match_and_caches_it():
    route = respx.get(GEO_URL).respond(200, json={"results": [
        {"id": 2267057, "name": "Lisbon", "latitude": 38.71667, "longitude": -9.13333, "country": "Portugal",
         "country_code": "PT", "admin1": "Lisbon", "timezone": "Europe/Lisbon", "population": 517802}]})
    geo = OpenMeteoGeocoder(client(), MemoryCache())
    found = await geo.geocode("  Lisbon ")
    assert found.display_name == "Lisbon, Portugal"                      # repeated parts ("Lisbon, Lisbon") are collapsed
    assert (found.latitude, found.longitude, found.timezone, found.country_code) == (38.71667, -9.13333,
                                                                                    "Europe/Lisbon", "PT")
    await geo.geocode("lisbon")                                           # same name after normalisation
    assert route.call_count == 1


@respx.mock
async def test_open_meteo_geocoder_no_results_key_means_not_found_and_is_cached():
    route = respx.get(GEO_URL).respond(200, json={"generationtime_ms": 0.3})        # no "results" key at all
    geo = OpenMeteoGeocoder(client(), MemoryCache())
    assert await geo.geocode("Zzzzzz") is None
    assert await geo.geocode("Zzzzzz") is None
    assert route.call_count == 1


@respx.mock
async def test_open_meteo_geocoder_rejects_malformed_results():
    respx.get(GEO_URL).respond(200, json={"results": [{"name": "X"}]})
    with pytest.raises(ProviderSchemaError):
        await OpenMeteoGeocoder(client(), MemoryCache()).geocode("X")


@respx.mock
async def test_nominatim_geocoder_reorders_the_bounding_box_to_south_west_north_east():
    respx.get(NOM_URL).respond(200, json=[{"lat": "41.3874", "lon": "2.1686", "display_name": "Barcelona, Spain",
                                           "boundingbox": ["41.32", "41.47", "2.05", "2.23"]}])
    found = await NominatimGeocoder(client("nominatim"), MemoryCache()).geocode("Barcelona")
    assert found.bbox == (41.32, 2.05, 41.47, 2.23) and found.latitude == 41.3874


@respx.mock
async def test_chain_falls_over_to_the_second_real_geocoder_when_the_first_is_down():
    respx.get(GEO_URL).respond(503)
    respx.get(NOM_URL).respond(200, json=[{"lat": "38.7", "lon": "-9.1", "display_name": "Lisbon, Portugal"}])
    chain = ChainedGeocoder([OpenMeteoGeocoder(client(), MemoryCache()), NominatimGeocoder(client("n"), MemoryCache())])
    found = await chain.geocode("Lisbon")
    assert found.provider == "nominatim"


@respx.mock
async def test_chain_distinguishes_an_outage_from_no_such_place():
    respx.get(GEO_URL).respond(503)
    respx.get(NOM_URL).respond(503)
    both_down = ChainedGeocoder([OpenMeteoGeocoder(client(), MemoryCache()), NominatimGeocoder(client("n"), MemoryCache())])
    with pytest.raises(ProviderError):
        await both_down.geocode("Lisbon")

    respx.get(GEO_URL).respond(200, json={})
    respx.get(NOM_URL).respond(503)
    one_answered = ChainedGeocoder([OpenMeteoGeocoder(client(), MemoryCache()), NominatimGeocoder(client("n"), MemoryCache())])
    assert await one_answered.geocode("Zzzzzz") is None                  # a real "not found" is not an outage
