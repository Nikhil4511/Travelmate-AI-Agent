"""Hotel provider contract. Real providers implement this in Phase 8."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.schemas.provider import ProviderCapabilities, ProviderResult
from app.schemas.travel import HotelOption, HotelQuery


@runtime_checkable
class HotelProvider(Protocol):
    name: str
    capabilities: ProviderCapabilities

    async def search(self, query: HotelQuery) -> ProviderResult[HotelOption]: ...
