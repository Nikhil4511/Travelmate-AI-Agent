"""How data must be PRESENTED to a person. The UI and API use these helpers instead of formatting prices themselves,
so a demo price cannot reach the screen without its label.

Rules (enforced here and by tests):
- LIVE / CACHED_LIVE: shown as real data (cached data shows its age).
- ESTIMATED: shown as "Estimate" (our own calculation, never a quote).
- DEMO: NEVER shown as a price. The amount is withheld and replaced by "Sample data (not a real price)".
- Anything unknown is treated like DEMO (fail closed).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.agents import DataSource
from app.schemas.provider import Provenance

BadgeKind = Literal["real", "cached", "estimate", "ai_notes", "demo"]

DEMO_PRICE_TEXT = "Sample data (not a real price)"
_BADGES: dict[str, tuple[BadgeKind, str]] = {
    Provenance.LIVE.value: ("real", "Live data"),
    Provenance.CACHED_LIVE.value: ("cached", "Real data (saved copy)"),
    Provenance.ESTIMATED.value: ("estimate", "Estimate"),
    "model_knowledge": ("ai_notes", "AI notes (unverified)"),
    Provenance.DEMO.value: ("demo", "Sample data"),
}


class Badge(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: BadgeKind
    label: str
    is_real: bool


class PriceDisplay(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    badge: Badge
    amount_shown: bool          # False when the number was withheld (demo or unknown)


class DataBadge(BaseModel):
    model_config = ConfigDict(frozen=True)

    area: str
    provider: str
    badge: Badge
    attribution: str | None


def badge_for(provenance: str) -> Badge:
    kind, label = _BADGES.get(str(provenance), _BADGES["demo"])       # unknown value: fail closed as sample data
    return Badge(kind=kind, label=label, is_real=kind in ("real", "cached"))


def age_text(fetched_at: datetime, now: datetime | None = None) -> str:
    seconds = max(int(((now or datetime.now(UTC)) - fetched_at).total_seconds()), 0)
    if seconds < 90:
        return "just now"
    if seconds < 5400:
        return f"{round(seconds / 60)} min ago"
    if seconds < 172_800:
        return f"{round(seconds / 3600)} h ago"
    return f"{round(seconds / 86_400)} days ago"


def price_display(amount: Decimal | None, currency: str, provenance: str, *, fetched_at: datetime | None = None,
                  now: datetime | None = None) -> PriceDisplay:
    badge = badge_for(provenance)
    if amount is None or badge.kind == "demo":
        return PriceDisplay(text=DEMO_PRICE_TEXT if badge.kind == "demo" else "Price not available", badge=badge,
                            amount_shown=False)
    text = f"{amount:,.2f} {currency}"
    if badge.kind == "estimate":
        text = f"≈ {text} (estimate)"
    elif badge.kind == "cached" and fetched_at is not None:
        text = f"{text} (saved {age_text(fetched_at, now)})"
    return PriceDisplay(text=text, badge=badge, amount_shown=True)


def data_badges(sources: list[DataSource]) -> list[DataBadge]:
    return [DataBadge(area=s.area, provider=s.provider, badge=badge_for(str(s.provenance)), attribution=s.attribution)
            for s in sources]
