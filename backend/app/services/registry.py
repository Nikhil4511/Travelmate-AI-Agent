"""Select provider implementations from settings.

A provider that is configured but not implemented raises ConfigError. It must never fall back silently to demo data,
because that could present sample data where live was expected. Flights and hotels stay DEMO until a real provider
(SerpApi) is configured: to add another, implement `FlightProvider` / `HotelProvider` and add it to the two `get_*`
functions below; nothing else changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.config import Settings
from app.core.exceptions import ConfigError
from app.services.cache import JsonCache
from app.services.currency.base import CurrencyConverter, IdentityConverter
from app.services.currency.exchangerate_api import ExchangeRateApiConverter, FallbackConverter
from app.services.currency.frankfurter import FrankfurterConverter
from app.services.discovery.base import DiscoveryProvider
from app.services.discovery.demo import DemoDiscoveryProvider
from app.services.discovery.osm import (
    DEFAULT_ENDPOINTS,
    QUERY_TIMEOUT_SECONDS,
    OpenStreetMapDiscoveryProvider,
)
from app.services.discovery.serpapi_maps import FallbackDiscovery, SerpApiMapsDiscoveryProvider
from app.services.external import ExternalApiClient
from app.services.flights.base import FlightProvider
from app.services.flights.demo import DemoFlightProvider
from app.services.flights.serpapi import SerpApiFlightProvider
from app.services.geocoding.base import Geocoder
from app.services.geocoding.chain import ChainedGeocoder
from app.services.geocoding.nominatim import NominatimGeocoder
from app.services.geocoding.open_meteo import OpenMeteoGeocoder
from app.services.hotels.base import HotelProvider
from app.services.hotels.demo import DemoHotelProvider
from app.services.hotels.serpapi import SerpApiHotelProvider
from app.services.weather.base import WeatherProvider
from app.services.weather.demo import DemoWeatherProvider
from app.services.weather.open_meteo import OpenMeteoWeatherProvider
from app.services.websearch.base import FallbackWebSearch, WebSearchProvider
from app.services.websearch.duckduckgo import DuckDuckGoWebSearch
from app.services.websearch.tavily import TavilyWebSearch


def get_flight_provider(settings: Settings, client: ExternalApiClient | None = None,
                        cache: JsonCache | None = None, geocoder: Geocoder | None = None) -> FlightProvider:
    if settings.flights_provider == "demo":
        return DemoFlightProvider()
    if settings.flights_provider == "serpapi" and client is not None and cache is not None:
        return SerpApiFlightProvider(client, cache, settings.serpapi_api_key, geocoder=geocoder)
    raise ConfigError(f"FLIGHTS_PROVIDER={settings.flights_provider!r} is not implemented yet (needs API credentials)")


def get_hotel_provider(settings: Settings, client: ExternalApiClient | None = None,
                       cache: JsonCache | None = None) -> HotelProvider:
    if settings.hotels_provider == "demo":
        return DemoHotelProvider()
    if settings.hotels_provider == "serpapi" and client is not None and cache is not None:
        return SerpApiHotelProvider(client, cache, settings.serpapi_api_key)
    raise ConfigError(f"HOTELS_PROVIDER={settings.hotels_provider!r} is not implemented yet (needs API credentials)")


@dataclass
class DataProviders:
    """Everything the workflow needs, plus the HTTP clients to close on shutdown."""

    flights: FlightProvider
    hotels: HotelProvider
    weather: WeatherProvider
    discovery: DiscoveryProvider
    geocoder: Geocoder | None = None
    converter: CurrencyConverter = field(default_factory=IdentityConverter)
    web_search: WebSearchProvider | None = None
    _clients: list[ExternalApiClient] = field(default_factory=list)

    async def aclose(self) -> None:
        for client in self._clients:
            await client.aclose()


def build_web_search(settings: Settings, cache: JsonCache,
                     tavily_client: ExternalApiClient) -> WebSearchProvider | None:
    """none -> no web research. auto -> Tavily first (if a key exists) with DuckDuckGo as the free fallback."""
    mode = settings.web_search_provider
    if mode == "none":
        return None
    ddg = DuckDuckGoWebSearch(cache)
    has_key = bool(settings.tavily_api_key.get_secret_value())
    if mode == "duckduckgo" or (mode == "auto" and not has_key):
        return ddg
    tavily = TavilyWebSearch(tavily_client, cache, settings.tavily_api_key)
    return tavily if mode == "tavily" else FallbackWebSearch([tavily, ddg])


def build_data_providers(settings: Settings, cache: JsonCache) -> DataProviders:
    clients: list[ExternalApiClient] = []

    def client(name: str, *, interval: float = 0.0, retries: int | None = None,
               timeout: float | None = None) -> ExternalApiClient:
        made = ExternalApiClient(
            name, user_agent=settings.nominatim_user_agent,
            timeout_seconds=settings.provider_timeout_seconds if timeout is None else timeout,
            max_retries=settings.provider_max_retries if retries is None else retries, min_interval_seconds=interval)
        clients.append(made)
        return made

    geocoder: Geocoder | None = None
    if settings.weather_provider == "open_meteo" or settings.discovery_provider == "osm":
        # Two independent REAL geocoders: if one is down the other answers. Nominatim's policy is 1 request/second.
        geocoder = ChainedGeocoder([OpenMeteoGeocoder(client("open-meteo-geocoding"), cache),
                                    NominatimGeocoder(client("nominatim", interval=1.1), cache)])

    weather: WeatherProvider
    if settings.weather_provider == "demo":
        weather = DemoWeatherProvider()
    elif settings.weather_provider == "open_meteo" and geocoder is not None:
        weather = OpenMeteoWeatherProvider(client("open-meteo"), geocoder, cache)
    else:
        raise ConfigError(f"WEATHER_PROVIDER={settings.weather_provider!r} is not implemented")

    use_maps = settings.discovery_provider in ("serpapi", "auto") and bool(settings.serpapi_api_key.get_secret_value())
    discovery: DiscoveryProvider
    if settings.discovery_provider == "demo":
        discovery = DemoDiscoveryProvider()
    else:
        osm: DiscoveryProvider | None = None
        if settings.discovery_provider != "serpapi" or not use_maps:
            if geocoder is None:
                raise ConfigError(f"DISCOVERY_PROVIDER={settings.discovery_provider!r} is not implemented")
            # The server may work for up to QUERY_TIMEOUT_SECONDS, so the HTTP wait must exceed that (a 10 s limit
            # made every busy-city query time out). Two servers are the retry: no per-server retry, so the whole
            # step stays under the 90 s node limit.
            osm = OpenStreetMapDiscoveryProvider(
                client("overpass", retries=0, timeout=QUERY_TIMEOUT_SECONDS + 10), geocoder, cache,
                endpoints=settings.overpass_url_list or DEFAULT_ENDPOINTS, radius_m=settings.discovery_radius_m)
        if use_maps:
            maps = SerpApiMapsDiscoveryProvider(client("serpapi-maps", retries=1), cache, settings.serpapi_api_key)
            discovery = FallbackDiscovery([maps, osm]) if osm is not None else maps
        elif osm is not None:
            discovery = osm
        else:
            raise ConfigError("DISCOVERY_PROVIDER needs a places provider")

    converter: CurrencyConverter
    if settings.currency_provider == "none":
        converter = IdentityConverter()
    elif settings.currency_provider == "frankfurter":
        # ECB rates first; the neighbouring currencies (NPR, BDT, LKR ...) are not published by the ECB.
        converter = FallbackConverter([FrankfurterConverter(client("frankfurter"), cache),
                                       ExchangeRateApiConverter(client("exchangerate-api"), cache)])
    elif settings.currency_provider == "exchangerate_api":
        converter = ExchangeRateApiConverter(client("exchangerate-api"), cache)
    else:
        raise ConfigError(f"CURRENCY_PROVIDER={settings.currency_provider!r} is not implemented")

    web_search = build_web_search(settings, cache, client("tavily", retries=1))
    travel_client = client("serpapi", retries=1) if "serpapi" in (settings.flights_provider,
                                                                  settings.hotels_provider) else None
    return DataProviders(flights=get_flight_provider(settings, travel_client, cache, geocoder),
                         hotels=get_hotel_provider(settings, travel_client, cache), weather=weather,
                         discovery=discovery, geocoder=geocoder, converter=converter, web_search=web_search,
                         _clients=clients)
