"""Provider-neutral travel queries and options (money is Decimal, never float)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.provider import ProvidedItem


class FlightQuery(BaseModel):
    model_config = ConfigDict(frozen=True)

    origin: str = Field(min_length=2, max_length=64)
    destination: str = Field(min_length=2, max_length=64)
    depart_date: date
    return_date: date | None = None
    adults: int = Field(1, ge=1, le=9)
    children: int = Field(0, ge=0, le=9)
    currency: str = Field("INR", pattern=r"^[A-Z]{3}$")
    travel_class: str = Field("economy", pattern=r"^(economy|premium_economy|business|first)$")

    @model_validator(mode="after")
    def _dates(self) -> FlightQuery:
        if self.return_date and self.return_date < self.depart_date:
            raise ValueError("return_date must not be before depart_date")
        return self


class HotelQuery(BaseModel):
    model_config = ConfigDict(frozen=True)

    destination: str = Field(min_length=2, max_length=64)
    check_in: date
    check_out: date
    adults: int = Field(1, ge=1, le=9)
    children: int = Field(0, ge=0, le=9)
    currency: str = Field("INR", pattern=r"^[A-Z]{3}$")

    @model_validator(mode="after")
    def _dates(self) -> HotelQuery:
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        return self


class FlightOption(ProvidedItem):
    airline: str
    flight_number: str
    departure_at: datetime
    arrival_at: datetime
    duration_minutes: int = Field(gt=0)
    stops: int = Field(ge=0)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    booking_url: str | None = None  # None unless the provider returned a real link; never fabricated
    cabin: str | None = None        # "Economy", "Business" ... as the provider reported it (None if it did not say)
    from_airport: str | None = None  # take-off airport name and code as the provider reported them
    from_code: str | None = None
    to_airport: str | None = None    # landing airport (the last stop of the journey)
    to_code: str | None = None


class HotelOption(ProvidedItem):
    name: str
    price_per_night: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    rating: float | None = Field(default=None, ge=0, le=10)  # None = unknown; never invented
    amenities: list[str] = Field(default_factory=list)
    booking_url: str | None = None
