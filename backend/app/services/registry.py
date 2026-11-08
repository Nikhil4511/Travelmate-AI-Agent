"""Select provider implementations from settings.

A provider that is configured but not implemented raises ConfigError. It must never fall
back silently to demo data, because that could present sample data where live was expected.
"""

from __future__ import annotations

from app.core.config import Settings
from app.core.exceptions import ConfigError
from app.services.flights.base import FlightProvider
from app.services.flights.demo import DemoFlightProvider
from app.services.hotels.base import HotelProvider
from app.services.hotels.demo import DemoHotelProvider


def get_flight_provider(settings: Settings) -> FlightProvider:
    if settings.flights_provider == "demo":
        return DemoFlightProvider()
    raise ConfigError(f"FLIGHTS_PROVIDER={settings.flights_provider!r} is not implemented yet (Phase 8)")


def get_hotel_provider(settings: Settings) -> HotelProvider:
    if settings.hotels_provider == "demo":
        return DemoHotelProvider()
    raise ConfigError(f"HOTELS_PROVIDER={settings.hotels_provider!r} is not implemented yet (Phase 8)")
