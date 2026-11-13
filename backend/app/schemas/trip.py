"""Trip request/response models. Unknown fields are rejected (no mass assignment of user_id, status, ...)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.common import StrictRequest

MAX_TRIP_DAYS = 90
MAX_PREFERENCES_BYTES = 8_192
MAX_PREFERENCES_DEPTH = 4
MAX_BUDGET = Decimal("1000000000")


def _depth(value: Any, level: int = 0) -> int:
    if isinstance(value, dict):
        return max([_depth(v, level + 1) for v in value.values()], default=level + 1)
    if isinstance(value, list):
        return max([_depth(v, level + 1) for v in value], default=level + 1)
    return level


class _Strict(StrictRequest):
    pass


class TripFields(_Strict):
    title: str = Field(min_length=1, max_length=200)
    destination_name: str = Field(min_length=1, max_length=200)
    origin: str | None = Field(default=None, max_length=200)
    start_date: date
    end_date: date
    adults: int = Field(default=1, ge=1, le=20)
    children: int = Field(default=0, ge=0, le=20)
    budget_total: Decimal | None = Field(default=None, ge=0, le=MAX_BUDGET, max_digits=12, decimal_places=2)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    preferences: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title", "destination_name")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("preferences")
    @classmethod
    def _bounded_preferences(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            size = len(json.dumps(value))
        except (TypeError, ValueError) as exc:
            raise ValueError("preferences must be plain JSON") from exc
        if size > MAX_PREFERENCES_BYTES or _depth(value) > MAX_PREFERENCES_DEPTH:
            raise ValueError("preferences too large or too deeply nested")
        return value

    @model_validator(mode="after")
    def _dates(self) -> TripFields:
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        if (self.end_date - self.start_date).days + 1 > MAX_TRIP_DAYS:
            raise ValueError(f"a trip may span at most {MAX_TRIP_DAYS} days")
        if self.start_date > datetime.now(UTC).date() + timedelta(days=3 * 365):
            raise ValueError("start_date is too far in the future")
        return self


class TripCreate(TripFields):
    pass


class TripUpdate(_Strict):
    """PATCH body: any subset of the editable fields."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    destination_name: str | None = Field(default=None, min_length=1, max_length=200)
    origin: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    adults: int | None = Field(default=None, ge=1, le=20)
    children: int | None = Field(default=None, ge=0, le=20)
    budget_total: Decimal | None = Field(default=None, ge=0, le=MAX_BUDGET, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    preferences: dict[str, Any] | None = None

    _check_prefs = field_validator("preferences")(TripFields._bounded_preferences.__func__)  # type: ignore[attr-defined]


class TripOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    destination_name: str
    origin: str | None
    start_date: date
    end_date: date
    adults: int
    children: int
    budget_total: Decimal | None
    currency: str
    preferences: dict[str, Any]
    status: str
    created_at: datetime
    updated_at: datetime


class TripPage(BaseModel):
    items: list[TripOut]
    total: int
    limit: int
    offset: int
