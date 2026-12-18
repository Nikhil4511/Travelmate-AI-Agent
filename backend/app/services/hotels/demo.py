"""DEMO hotel provider: deterministic, fictional sample data. No ratings, no links."""

from __future__ import annotations

import hashlib
from decimal import Decimal

from app.schemas.provider import DEMO_DISCLAIMER, Provenance, ProviderCapabilities, ProviderResult, ResultStatus
from app.schemas.travel import HotelOption, HotelQuery

_TIERS = [("Demo Budget Stay (sample)", 45, ["wifi"]),
          ("Demo Comfort Hotel (sample)", 110, ["wifi", "breakfast"]),
          ("Demo Grand Resort (sample)", 260, ["wifi", "breakfast", "pool", "spa"])]


class DemoHotelProvider:
    name = "demo"
    capabilities = ProviderCapabilities()

    async def search(self, query: HotelQuery) -> ProviderResult[HotelOption]:
        seed = int(hashlib.sha256(f"{query.destination}|{query.check_in}".encode()).hexdigest(), 16)
        items = [
            HotelOption(
                provider=self.name,
                provenance=Provenance.DEMO,
                name=name,
                price_per_night=(Decimal(base) + Decimal((seed >> (i * 4)) % 30)).quantize(Decimal("0.01")),
                currency=query.currency,
                rating=None,        # never invent ratings
                amenities=amenities,
                booking_url=None,   # never invent links
            )
            for i, (name, base, amenities) in enumerate(_TIERS)
        ]
        return ProviderResult[HotelOption](
            status=ResultStatus.OK, provider=self.name, provenance=Provenance.DEMO, items=items,
            disclaimer=DEMO_DISCLAIMER,
        )
