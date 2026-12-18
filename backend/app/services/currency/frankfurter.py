"""Real exchange rates from Frankfurter (European Central Bank reference rates; free, no key).

Rates are published once per working day, so a conversion is accurate for planning, not for a bank transfer.
Only the ~30 currencies the ECB publishes are available: anything else raises `CurrencyUnavailable`, and the budget
says so.
If the live API fails, a saved rate (up to 7 days old) is used and labelled `cached_live` with its date; with none, the
conversion fails rather than guessing.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from app.core.exceptions import ProviderError
from app.core.logging import get_logger
from app.schemas.provider import Provenance
from app.services.cache import JsonCache
from app.services.currency.base import Conversion, CurrencyUnavailable
from app.services.external import ExternalApiClient

log = get_logger(__name__)

# v1 is documented as deprecated but still working; the URL is a constructor argument so v2 can be adopted later.
URL = "https://api.frankfurter.dev/v1/latest"
RATE_TTL_SECONDS = 6 * 3600
SOURCE = "ECB reference rate via Frankfurter"
_CODE = re.compile(r"^[A-Z]{3}$")


class FrankfurterConverter:
    def __init__(self, client: ExternalApiClient, cache: JsonCache, *, url: str = URL) -> None:
        self._client, self._cache, self._url = client, cache, url

    async def convert(self, amount: Decimal, source: str, target: str) -> Conversion:
        if not (_CODE.match(source) and _CODE.match(target)):
            raise CurrencyUnavailable()
        if source == target:
            return Conversion(amount=amount, rate=Decimal(1), provenance=Provenance.ESTIMATED)
        rate, rate_date, provenance = await self._rate(source, target)
        converted = (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return Conversion(amount=converted, rate=rate, provenance=provenance, rate_date=rate_date, source=SOURCE)

    async def _rate(self, source: str, target: str) -> tuple[Decimal, date | None, Provenance]:
        key = f"fx:{source}:{target}"
        hit = await self._cache.get(key)
        if hit is not None:
            return *_unpack(hit.value), Provenance.CACHED_LIVE
        try:
            payload = await self._client.get_json(self._url, params={"base": source, "symbols": target})
            rate, rate_date = _parse(payload, target)
        except ProviderError as exc:
            stale = await self._cache.get(key, stale_ok=True)
            if stale is not None:
                log.warning("fx_stale_rate_used", pair=f"{source}/{target}", error_code=exc.error_code)
                return *_unpack(stale.value), Provenance.CACHED_LIVE
            log.warning("fx_unavailable", pair=f"{source}/{target}", error_code=exc.error_code)
            raise CurrencyUnavailable() from None
        await self._cache.set(key, {"rate": str(rate), "date": rate_date.isoformat() if rate_date else None},
                              RATE_TTL_SECONDS)
        return rate, rate_date, Provenance.LIVE


def _parse(payload: Any, target: str) -> tuple[Decimal, date | None]:
    try:
        raw = payload["rates"][target]
        rate = Decimal(str(raw))
        if not rate.is_finite() or rate <= 0 or isinstance(raw, bool):
            raise ValueError
        stamp = payload.get("date")
        return rate, date.fromisoformat(stamp) if isinstance(stamp, str) else None
    except (KeyError, TypeError, ValueError, InvalidOperation):
        raise CurrencyUnavailable() from None


def _unpack(value: Any) -> tuple[Decimal, date | None]:
    stamp = value.get("date")
    return Decimal(value["rate"]), date.fromisoformat(stamp) if stamp else None
