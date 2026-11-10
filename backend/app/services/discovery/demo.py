"""DEMO discovery: fictional places on a fictional grid. Coordinates are NOT real locations."""

from __future__ import annotations

import hashlib

from app.schemas.discovery import DiscoveryQuery, Place, PlaceCategory
from app.schemas.provider import DEMO_DISCLAIMER, Provenance, ProviderCapabilities, ProviderResult, ResultStatus

_NAMES = {
    PlaceCategory.RESTAURANT: "Demo Bistro", PlaceCategory.CAFE: "Demo Café", PlaceCategory.SHOPPING: "Demo Market",
    PlaceCategory.ATTRACTION: "Demo Landmark", PlaceCategory.EXPERIENCE: "Demo Workshop",
}
_HOURS = {  # (opens, closes, visit minutes)
    PlaceCategory.RESTAURANT: ("12:00", "22:00", 75), PlaceCategory.CAFE: ("08:00", "18:00", 40),
    PlaceCategory.SHOPPING: ("10:00", "20:00", 60), PlaceCategory.ATTRACTION: ("09:00", "17:00", 90),
    PlaceCategory.EXPERIENCE: ("10:00", "16:00", 120),
}


class DemoDiscoveryProvider:
    name = "demo"
    capabilities = ProviderCapabilities()

    async def search(self, query: DiscoveryQuery) -> ProviderResult[Place]:
        seed = int(hashlib.sha256(query.destination.encode()).hexdigest(), 16)
        centre_lat, centre_lon = 10 + seed % 40, 10 + (seed >> 8) % 60
        items: list[Place] = []
        for category in query.categories:
            opens, closes, minutes = _HOURS[category]
            for i in range(query.limit_per_category):
                jitter = int(hashlib.sha256(f"{seed}|{category}|{i}".encode()).hexdigest(), 16)
                items.append(Place(
                    provider=self.name, provenance=Provenance.DEMO, place_id=f"demo-{category.value}-{i + 1}",
                    name=f"{_NAMES[category]} {i + 1} (sample)", category=category,
                    latitude=centre_lat + ((jitter % 200) - 100) / 4000,          # roughly within 3 km
                    longitude=centre_lon + (((jitter >> 12) % 200) - 100) / 4000,
                    opens=opens, closes=closes, typical_visit_minutes=minutes, rating=None, url=None,
                ))
        return ProviderResult[Place](status=ResultStatus.OK, provider=self.name, provenance=Provenance.DEMO,
                                     items=items, disclaimer=DEMO_DISCLAIMER)
