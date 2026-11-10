"""Structured output the model must produce for a traveller's free-text request.

LLM-output schemas follow OpenAI strict-mode rules (checked by a test): every field is required, optional values
are `X | None`, no non-null defaults. Length/format limits live in validators (they run when we parse the answer,
and do not change the JSON schema sent to the provider).
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, field_validator


class TripIntent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination: str | None
    origin: str | None
    start_date: date | None
    end_date: date | None
    travelers: int | None
    budget_total: float | None
    currency: str | None
    interests: list[str]
    missing_info: list[str]

    @field_validator("destination", "origin")
    @classmethod
    def _place(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if len(value) > 120:
            raise ValueError("place name too long")
        return value

    @field_validator("travelers")
    @classmethod
    def _travelers(cls, value: int | None) -> int | None:
        if value is not None and not 1 <= value <= 20:
            raise ValueError("travelers must be between 1 and 20")
        return value

    @field_validator("budget_total")
    @classmethod
    def _budget(cls, value: float | None) -> float | None:
        if value is not None and not 0 < value < 10_000_000:
            raise ValueError("budget out of range")
        return value

    @field_validator("currency")
    @classmethod
    def _currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().upper()
        if len(value) != 3 or not value.isalpha():
            raise ValueError("currency must be a 3-letter code")
        return value

    @field_validator("interests", "missing_info")
    @classmethod
    def _short_list(cls, value: list[str]) -> list[str]:
        if len(value) > 12:
            raise ValueError("too many items")
        return [item.strip()[:80] for item in value if item.strip()]
