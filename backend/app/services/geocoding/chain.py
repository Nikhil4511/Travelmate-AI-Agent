"""Try geocoders in order. Falling back between two REAL geocoders is honest; inventing coordinates is not."""

from __future__ import annotations

from collections.abc import Sequence

from app.core.exceptions import ProviderError
from app.core.logging import get_logger
from app.services.geocoding.base import Geocoder, GeoLocation

logger = get_logger(__name__)


class ChainedGeocoder:
    name = "geocoder_chain"

    def __init__(self, geocoders: Sequence[Geocoder]) -> None:
        if not geocoders:
            raise ValueError("at least one geocoder is required")
        self._geocoders = list(geocoders)

    async def geocode(self, name: str) -> GeoLocation | None:
        last: ProviderError | None = None
        answered = False
        for geocoder in self._geocoders:
            try:
                found = await geocoder.geocode(name)
            except ProviderError as exc:
                logger.warning("geocoder_failed", geocoder=geocoder.name, error_code=exc.error_code)
                last = exc
                continue
            answered = True
            if found is not None:
                return found
        if not answered and last is not None:
            raise last              # nobody could answer: that is an outage, not "no such place"
        return None
