"""DEMO flight provider: deterministic, fictional sample data. Never live, never bookable."""

from __future__ import annotations

import hashlib
from datetime import datetime, time, timedelta
from decimal import Decimal

from app.schemas.provider import DEMO_DISCLAIMER, Provenance, ProviderCapabilities, ProviderResult, ResultStatus
from app.schemas.travel import FlightOption, FlightQuery

_AIRLINES = ["Demo Air (sample)", "Sample Wings (sample)", "Example Jet (sample)"]


class DemoFlightProvider:
    name = "demo"
    capabilities = ProviderCapabilities()  # supplies no live prices, ratings, availability or links

    async def search(self, query: FlightQuery) -> ProviderResult[FlightOption]:
        seed = int(hashlib.sha256(f"{query.origin}|{query.destination}|{query.depart_date}".encode()).hexdigest(), 16)
        items: list[FlightOption] = []
        for i, airline in enumerate(_AIRLINES):
            depart = datetime.combine(query.depart_date, time(6 + i * 4, 30))
            minutes = 150 + (seed >> (i * 8)) % 480
            price = Decimal(120 + (seed >> (i * 5)) % 700) * (query.adults + Decimal("0.75") * query.children)
            items.append(
                FlightOption(
                    provider=self.name,
                    provenance=Provenance.DEMO,
                    airline=airline,
                    flight_number=f"DEMO-{100 + i}",
                    departure_at=depart,
                    arrival_at=depart + timedelta(minutes=minutes),
                    duration_minutes=minutes,
                    stops=i % 3,
                    price=price.quantize(Decimal("0.01")),
                    currency=query.currency,
                    booking_url=None,
                )
            )
        return ProviderResult[FlightOption](
            status=ResultStatus.OK, provider=self.name, provenance=Provenance.DEMO, items=items,
            disclaimer=DEMO_DISCLAIMER,
        )
