"""Currency conversion contract. Money is Decimal everywhere; a missing rate is an error, never a guess."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol, runtime_checkable

from app.core.exceptions import ProviderError
from app.schemas.provider import Provenance


class CurrencyUnavailable(ProviderError):
    error_code = "currency_unavailable"
    default_message = "No exchange rate is available for that currency pair."


@dataclass(frozen=True)
class Conversion:
    amount: Decimal
    rate: Decimal
    provenance: Provenance
    rate_date: date | None = None
    source: str = ""            # where the rate came from, for the budget's notes; empty = no conversion happened


@runtime_checkable
class CurrencyConverter(Protocol):
    async def convert(self, amount: Decimal, source: str, target: str) -> Conversion: ...


class IdentityConverter:
    """Converts only between identical currencies. The default until a real rate provider exists."""

    async def convert(self, amount: Decimal, source: str, target: str) -> Conversion:
        if source != target:
            raise CurrencyUnavailable()
        return Conversion(amount=amount, rate=Decimal(1), provenance=Provenance.ESTIMATED)


class StaticRatesConverter:
    """Fixed rates supplied by the caller (tests, or an owner-provided table). Always labelled with `provenance`."""

    def __init__(self, rates: dict[tuple[str, str], Decimal], provenance: Provenance = Provenance.DEMO) -> None:
        self._rates = rates
        self._provenance = provenance

    async def convert(self, amount: Decimal, source: str, target: str) -> Conversion:
        if source == target:
            return Conversion(amount=amount, rate=Decimal(1), provenance=self._provenance)
        rate = self._rates.get((source, target))
        if rate is None:
            raise CurrencyUnavailable()
        return Conversion(amount=(amount * rate).quantize(Decimal("0.01")), rate=rate, provenance=self._provenance)
