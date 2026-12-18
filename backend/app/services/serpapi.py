"""Shared pieces for the SerpApi (Google Flights / Google Hotels) providers."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.exceptions import ProviderAuthError, ProviderError, ProviderRateLimited, ProviderSchemaError

SEARCH_URL = "https://serpapi.com/search"
NO_RESULTS_MARKERS = ("hasn't returned any results", "no results")


def check_payload(payload: Any) -> bool:
    """Validate a SerpApi JSON body. Returns True when it is a normal answer, False for an honest 'no results'.

    Upstream error text is never copied into our messages (it can echo request details); it only picks the error type.
    """
    if not isinstance(payload, dict):
        raise ProviderSchemaError()
    error = payload.get("error")
    if error is None:
        return True
    text = str(error).lower()
    if any(marker in text for marker in NO_RESULTS_MARKERS):
        return False
    if "api key" in text or ("invalid" in text and "key" in text):
        raise ProviderAuthError()
    if "run out of searches" in text or "limit" in text or "plan" in text:
        raise ProviderRateLimited()
    raise ProviderError("The travel price provider could not complete this search.")


def money(value: Any) -> Decimal | None:
    """A positive price as Decimal, or None. Prices are never invented or defaulted."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return amount if amount > 0 else None


def safe_link(value: Any) -> str | None:
    """Only a plain http(s) URL returned by the provider; anything else is dropped."""
    if isinstance(value, str) and value.startswith(("https://", "http://")) and len(value) <= 2000:
        return value
    return None
