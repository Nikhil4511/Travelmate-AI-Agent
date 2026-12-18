"""Exchange rates from open.er-api.com (ExchangeRate-API's free open endpoint; no key).

Used after Frankfurter, which (ECB) has no rupee neighbours: NPR, BDT, LKR, BTN, PKR, MVR. Rates update about daily.
Attribution is required by the provider, so `source` names it. A failure is `CurrencyUnavailable`, never a guess.
"""

from __future__ import annotations

import re
from datetime import UTC, date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from typing import Any

from app.core.exceptions import ProviderError
from app.core.logging import get_logger
from app.schemas.provider import Provenance
from app.services.cache import JsonCache
from app.services.currency.base import Conversion, CurrencyConverter, CurrencyUnavailable
from app.services.external import ExternalApiClient

log = get_logger(__name__)
URL = "https://open.er-api.com/v6/latest"
RATE_TTL_SECONDS = 6 * 3600
SOURCE = "Rates by Exchange Rate API (open.er-api.com)"
_CODE = re.compile(r"^[A-Z]{3}$")


class ExchangeRateApiConverter:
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
        key = f"fx2:{source}:{target}"
        hit = await self._cache.get(key)
        if hit is not None:
            return *_unpack(hit.value), Provenance.CACHED_LIVE
        try:
            payload = await self._client.get_json(f"{self._url}/{source}")
            rate, rate_date = parse(payload, target)
        except ProviderError as exc:
            stale = await self._cache.get(key, stale_ok=True)
            if stale is not None:
                log.warning("fx2_stale_rate_used", pair=f"{source}/{target}", error_code=exc.error_code)
                return *_unpack(stale.value), Provenance.CACHED_LIVE
            log.warning("fx2_unavailable", pair=f"{source}/{target}", error_code=exc.error_code)
            raise CurrencyUnavailable() from None
        await self._cache.set(key, {"rate": str(rate), "date": rate_date.isoformat() if rate_date else None},
                              RATE_TTL_SECONDS)
        return rate, rate_date, Provenance.LIVE


def parse(payload: Any, target: str) -> tuple[Decimal, date | None]:
    try:
        if payload.get("result") != "success":
            raise ValueError
        raw = payload["rates"][target]
        rate = Decimal(str(raw))
        if not rate.is_finite() or rate <= 0 or isinstance(raw, bool):
            raise ValueError
        stamp = payload.get("time_last_update_utc")
        when = parsedate_to_datetime(stamp).astimezone(UTC).date() if isinstance(stamp, str) else None
        return rate, when
    except (KeyError, TypeError, ValueError, InvalidOperation, AttributeError):
        raise CurrencyUnavailable() from None


def _unpack(value: Any) -> tuple[Decimal, date | None]:
    stamp = value.get("date")
    return Decimal(value["rate"]), date.fromisoformat(stamp) if stamp else None


class FallbackConverter:
    """Asks each converter in turn; the first that has the pair wins."""

    def __init__(self, converters: list[CurrencyConverter]) -> None:
        self._converters = converters

    async def convert(self, amount: Decimal, source: str, target: str) -> Conversion:
        for converter in self._converters:
            try:
                return await converter.convert(amount, source, target)
            except CurrencyUnavailable:
                continue
        raise CurrencyUnavailable()

