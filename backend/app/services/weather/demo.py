"""DEMO weather: deterministic fictional values. Never a real forecast."""

from __future__ import annotations

import hashlib
from datetime import timedelta

from app.schemas.provider import DEMO_DISCLAIMER, Provenance, ProviderCapabilities, ProviderResult, ResultStatus
from app.schemas.weather import DailyWeather, WeatherQuery

_CONDITIONS = ["sunny (sample)", "cloudy (sample)", "rain (sample)", "windy (sample)"]


class DemoWeatherProvider:
    name = "demo"
    capabilities = ProviderCapabilities()

    async def forecast(self, query: WeatherQuery) -> ProviderResult[DailyWeather]:
        items: list[DailyWeather] = []
        for offset in range((query.end_date - query.start_date).days + 1):
            day = query.start_date + timedelta(days=offset)
            seed = int(hashlib.sha256(f"{query.destination}|{day}".encode()).hexdigest(), 16)
            condition = _CONDITIONS[seed % len(_CONDITIONS)]
            low = 8 + (seed >> 3) % 12
            items.append(DailyWeather(
                provider=self.name, provenance=Provenance.DEMO, day=day, temp_min_c=float(low),
                temp_max_c=float(low + 4 + (seed >> 7) % 8),
                precipitation_probability_pct=85 if "rain" in condition else (seed >> 11) % 40,
                condition=condition, kind="climate_normal",   # demo never pretends to be a forecast
            ))
        return ProviderResult[DailyWeather](status=ResultStatus.OK, provider=self.name, provenance=Provenance.DEMO,
                                            items=items, disclaimer=DEMO_DISCLAIMER)
