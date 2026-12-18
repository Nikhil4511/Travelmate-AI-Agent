"""Weather query and daily result. `kind` keeps real forecasts apart from climate averages."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.provider import ProvidedItem


class WeatherQuery(BaseModel):
    model_config = ConfigDict(frozen=True)

    destination: str = Field(min_length=2, max_length=64)
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def _dates(self) -> WeatherQuery:
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        if (self.end_date - self.start_date).days > 60:
            raise ValueError("weather range limited to 61 days")
        return self


class DailyWeather(ProvidedItem):
    day: date
    temp_min_c: float = Field(ge=-90, le=60)
    temp_max_c: float = Field(ge=-90, le=60)
    precipitation_probability_pct: int | None = Field(default=None, ge=0, le=100)
    condition: str
    # forecast = a prediction for that date; climate_normal = a long-run average for that time of year (NOT a forecast)
    kind: Literal["forecast", "climate_normal"]

    @model_validator(mode="after")
    def _range(self) -> DailyWeather:
        if self.temp_max_c < self.temp_min_c:
            raise ValueError("temp_max_c must not be below temp_min_c")
        return self
