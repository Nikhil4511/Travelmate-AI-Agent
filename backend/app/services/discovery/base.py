"""Local-discovery provider contract (Nominatim/Overpass or similar arrive with the real-API phase)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.schemas.discovery import DiscoveryQuery, Place
from app.schemas.provider import ProviderCapabilities, ProviderResult


@runtime_checkable
class DiscoveryProvider(Protocol):
    name: str
    capabilities: ProviderCapabilities

    async def search(self, query: DiscoveryQuery) -> ProviderResult[Place]: ...
