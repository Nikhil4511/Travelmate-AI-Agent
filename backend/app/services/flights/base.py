"""Flight provider contract. Real providers (e.g. Amadeus) implement this in Phase 8."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.schemas.provider import ProviderCapabilities, ProviderResult
from app.schemas.travel import FlightOption, FlightQuery


@runtime_checkable
class FlightProvider(Protocol):
    name: str
    capabilities: ProviderCapabilities

    async def search(self, query: FlightQuery) -> ProviderResult[FlightOption]: ...
