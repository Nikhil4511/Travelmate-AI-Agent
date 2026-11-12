"""How data is PRESENTED. Mirror of backend/app/schemas/presentation.py (the frontend image cannot import the backend);
backend/tests/unit/test_frontend_presentation_parity.py keeps the two identical.

Rules: DEMO amounts are never shown (replaced by "Sample data (not a real price)"); unknown
provenance fails closed as demo; estimates are labelled; cached data shows its age; only live and
cached-live data count as real.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

BadgeKind = Literal["real", "cached", "estimate", "ai_notes", "demo"]
DEMO_PRICE_TEXT = "Sample data (not a real price)"
_BADGES: dict[str, tuple[BadgeKind, str]] = {
    "live": ("real", "Live data"),
    "cached_live": ("cached", "Real data (saved copy)"),
    "estimated": ("estimate", "Estimate"),
    "model_knowledge": ("ai_notes", "AI notes (unverified)"),
    "demo": ("demo", "Sample data"),
}


@dataclass(frozen=True)
class Badge:
    kind: BadgeKind
    label: str
    is_real: bool


@dataclass(frozen=True)
class PriceDisplay:
    text: str
    badge: Badge
    amount_shown: bool


def badge_for(provenance: str) -> Badge:
    kind, label = _BADGES.get(str(provenance), _BADGES["demo"])
    return Badge(kind, label, kind in ("real", "cached"))


def age_text(fetched_at: datetime, now: datetime | None = None) -> str:
    seconds = max(int(((now or datetime.now(UTC)) - fetched_at).total_seconds()), 0)
    if seconds < 90:
        return "just now"
    if seconds < 5400:
        return f"{round(seconds / 60)} min ago"
    if seconds < 172_800:
        return f"{round(seconds / 3600)} h ago"
    return f"{round(seconds / 86_400)} days ago"


def to_decimal(value: Any) -> Decimal | None:
    try:
        return None if value is None else Decimal(str(value))
    except InvalidOperation:
        return None


def price_display(amount: Any, currency: str, provenance: str, *, fetched_at: datetime | None = None,
                  now: datetime | None = None) -> PriceDisplay:
    badge = badge_for(provenance)
    value = to_decimal(amount)
    if value is None or badge.kind == "demo":
        return PriceDisplay(DEMO_PRICE_TEXT if badge.kind == "demo" else "Price not available", badge, False)
    text = f"{value:,.2f} {currency}"
    if badge.kind == "estimate":
        text = f"≈ {text} (estimate)"
    elif badge.kind == "cached" and fetched_at is not None:
        text = f"{text} (saved {age_text(fetched_at, now)})"
    return PriceDisplay(text, badge, True)
