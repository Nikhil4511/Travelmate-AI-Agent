"""Places (restaurants, cafes, shops, attractions, experiences) with coordinates."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.provider import ProvidedItem

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class PlaceCategory(StrEnum):
    RESTAURANT = "restaurant"
    CAFE = "cafe"
    SHOPPING = "shopping"
    ATTRACTION = "attraction"
    EXPERIENCE = "experience"


class DiscoveryQuery(BaseModel):
    model_config = ConfigDict(frozen=True)

    destination: str = Field(min_length=2, max_length=64)
    categories: tuple[PlaceCategory, ...] = tuple(PlaceCategory)
    limit_per_category: int = Field(4, ge=1, le=10)


class Place(ProvidedItem):
    place_id: str = Field(min_length=1, max_length=64)
    name: str
    category: PlaceCategory
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    opens: str | None = None             # local "HH:MM"; None = unknown (never guessed)
    closes: str | None = None
    typical_visit_minutes: int | None = Field(default=None, ge=5, le=600)
    rating: float | None = Field(default=None, ge=0, le=10)
    url: str | None = None

    @field_validator("opens", "closes")
    @classmethod
    def _time(cls, value: str | None) -> str | None:
        if value is not None and not _HHMM.match(value):
            raise ValueError("time must be HH:MM")
        return value
