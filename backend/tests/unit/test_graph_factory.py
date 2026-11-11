"""Provider selection from settings: real free providers by default, demo only where no credentials exist."""

from __future__ import annotations

import pytest

from app.core.exceptions import ConfigError
from app.llm import LLMGateway
from app.services.cache import MemoryCache
from app.services.discovery.demo import DemoDiscoveryProvider
from app.services.discovery.osm import OpenStreetMapDiscoveryProvider
from app.services.flights.demo import DemoFlightProvider
from app.services.graph_factory import build_graph_deps
from app.services.hotels.demo import DemoHotelProvider
from app.services.registry import build_data_providers
from app.services.weather.demo import DemoWeatherProvider
from app.services.weather.open_meteo import OpenMeteoWeatherProvider
from tests.conftest import make_settings


async def test_defaults_use_real_weather_and_places_but_demo_flights_and_hotels():
    providers = build_data_providers(make_settings(), MemoryCache())
    try:
        assert isinstance(providers.weather, OpenMeteoWeatherProvider)
        assert isinstance(providers.discovery, OpenStreetMapDiscoveryProvider)
        assert isinstance(providers.flights, DemoFlightProvider) and isinstance(providers.hotels, DemoHotelProvider)
        assert providers.geocoder is not None
    finally:
        await providers.aclose()


async def test_demo_switches_need_no_network_clients():
    providers = build_data_providers(make_settings(weather_provider="demo", discovery_provider="demo"), MemoryCache())
    assert isinstance(providers.weather, DemoWeatherProvider) and isinstance(providers.discovery, DemoDiscoveryProvider)
    assert providers.geocoder is None


def test_a_configured_but_unbuilt_flight_provider_is_an_error_not_a_silent_demo():
    with pytest.raises(ConfigError):
        build_data_providers(make_settings(flights_provider="amadeus", amadeus_client_id="x",
                                           amadeus_client_secret="y"), MemoryCache())


async def test_graph_deps_are_built_from_settings_and_adk_stays_off_by_default():
    settings = make_settings()
    deps, providers = build_graph_deps(settings, LLMGateway(settings, model_factory=lambda tier: None), MemoryCache())
    try:
        assert deps.weather is providers.weather and deps.discovery is providers.discovery
        assert deps.destination_specialist is None
    finally:
        await providers.aclose()
