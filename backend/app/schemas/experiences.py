"""Traveller experience and local-research API models."""

from __future__ import annotations

import re
import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import StrictRequest


def destination_key(text: str) -> str:
    """Matching key: the city part (before a comma), lower-cased, single spaces."""
    return " ".join(text.split(",")[0].lower().split())[:120]


class ExperienceIn(StrictRequest):
    destination: str = Field(min_length=2, max_length=120)
    title: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=20, max_length=2000)
    rating: int = Field(ge=1, le=5)
    visited_on: str | None = Field(default=None, max_length=7)

    @field_validator("destination", "title", "body")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("visited_on")
    @classmethod
    def _month(cls, value: str | None) -> str | None:
        if value in (None, ""):
            return None
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
            raise ValueError("must look like 2026-03")
        return value


class ExperienceOut(BaseModel):
    id: uuid.UUID
    destination: str
    title: str
    body: str
    rating: int
    visited_on: str | None
    author: str            # display name only: never an e-mail address
    created_at: datetime
    mine: bool


class WebHitOut(BaseModel):
    title: str
    url: str
    snippet: str
    domain: str
    provider: str


class ResearchTopic(BaseModel):
    title: str
    hits: list[WebHitOut]
    error: str | None = None


class ResearchOut(BaseModel):
    destination: str
    topics: list[ResearchTopic]
    fetched_at: datetime
    note: str
