"""Turn a place name into coordinates. Real providers only: there is no demo geocoder (fictional coordinates would be
silently wrong for the weather and places providers that depend on them)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


class GeoLocation(BaseModel):
    model_config = ConfigDict(frozen=True)

    query: str
    display_name: str                      # "Lisbon, Lisbon, Portugal": shown so the user can spot a wrong match
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    country_code: str | None = None
    timezone: str | None = None
    provider: str
    bbox: tuple[float, float, float, float] | None = None   # south, west, north, east when the provider knows it


@runtime_checkable
class Geocoder(Protocol):
    name: str

    async def geocode(self, name: str) -> GeoLocation | None:
        """The best match, or None when nothing matches. Raises ProviderError subclasses on upstream failure."""
        ...
