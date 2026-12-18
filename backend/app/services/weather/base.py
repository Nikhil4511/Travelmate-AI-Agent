"""Weather provider contract. Real providers (Open-Meteo, ...) arrive with the real-API phase."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.schemas.provider import ProviderCapabilities, ProviderResult
from app.schemas.weather import DailyWeather, WeatherQuery


@runtime_checkable
class WeatherProvider(Protocol):
    name: str
    capabilities: ProviderCapabilities

    async def forecast(self, query: WeatherQuery) -> ProviderResult[DailyWeather]: ...
