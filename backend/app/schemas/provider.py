"""Provider-independent result types. Truthfulness is enforced here, not by convention.

Every item from every provider carries a `Provenance`. A DEMO result must carry a
disclaimer, so sample data cannot be passed off as a live price or real availability.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Provenance(StrEnum):
    LIVE = "live"                  # fetched from the provider just now
    CACHED_LIVE = "cached_live"    # real provider data served from cache; fetched_at says how old
    ESTIMATED = "estimated"        # computed by us from a stated basis (never presented as a quote)
    DEMO = "demo"                  # fictional sample data for development


class ResultStatus(StrEnum):
    OK = "ok"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"


def _now() -> datetime:
    return datetime.now(UTC)


class ProvidedItem(BaseModel):
    """Base for anything a provider returns. Provenance travels with each item so it survives persistence."""

    model_config = ConfigDict(frozen=True)

    provider: str
    provenance: Provenance
    fetched_at: datetime = Field(default_factory=_now)


T = TypeVar("T", bound=ProvidedItem)

DEMO_DISCLAIMER = "Sample data for development. Not a real price, rating or availability."


class ProviderCapabilities(BaseModel):
    """What a provider can honestly supply. The UI hides or labels what it cannot."""

    model_config = ConfigDict(frozen=True)

    has_live_prices: bool = False
    has_ratings: bool = False
    has_availability: bool = False
    has_booking_links: bool = False


class ProviderResult(BaseModel, Generic[T]):  # noqa: UP046  pydantic generic model; explicit Generic keeps it simple
    status: ResultStatus
    provider: str
    provenance: Provenance
    items: list[T] = Field(default_factory=list)
    fetched_at: datetime = Field(default_factory=_now)
    error: str | None = None
    disclaimer: str | None = None
    attribution: str | None = None      # data licence credit the UI must show (OpenStreetMap, Open-Meteo)

    @model_validator(mode="after")
    def _enforce_truthfulness(self) -> ProviderResult[T]:
        if self.provenance is Provenance.DEMO and not self.disclaimer:
            raise ValueError("DEMO results must carry a disclaimer")
        if self.status is ResultStatus.FAILED and not self.error:
            raise ValueError("FAILED results must carry an error")
        live = (Provenance.LIVE, Provenance.CACHED_LIVE)
        # A live result may also contain items we computed ourselves from real data (e.g. a climate average): those stay
        # labelled ESTIMATED. Nothing else may differ, and DEMO can never be mixed with anything.
        mismatched = [i for i in self.items if i.provenance is not self.provenance
                      and not (self.provenance in live and i.provenance is Provenance.ESTIMATED)]
        if mismatched:
            raise ValueError("item provenance must match the result provenance")
        return self

    @property
    def is_live(self) -> bool:
        return self.provenance in (Provenance.LIVE, Provenance.CACHED_LIVE)
