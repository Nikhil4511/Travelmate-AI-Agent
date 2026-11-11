"""Demo data must never reach a person looking like real data. These tests fail closed."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.schemas.agents import TravelPlan
from app.schemas.presentation import DEMO_PRICE_TEXT, age_text, badge_for, data_badges, price_display
from app.schemas.provider import Provenance
from tests.unit.test_workflow import HAPPY, make, start

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)


def test_demo_price_is_withheld_and_labelled_as_sample():
    shown = price_display(Decimal("432.10"), "EUR", "demo")
    assert shown.text == DEMO_PRICE_TEXT and not shown.amount_shown and not shown.badge.is_real
    assert "432" not in shown.text and "EUR" not in shown.text


def test_unknown_provenance_fails_closed_like_demo():
    shown = price_display(Decimal("99"), "USD", "something-new")
    assert not shown.amount_shown and shown.badge.kind == "demo" and not shown.badge.is_real


def test_live_price_is_shown_as_real():
    shown = price_display(Decimal("1234.5"), "USD", Provenance.LIVE.value)
    assert shown.text == "1,234.50 USD" and shown.amount_shown and shown.badge.is_real


def test_cached_price_shows_its_age():
    shown = price_display(Decimal("80"), "EUR", Provenance.CACHED_LIVE.value,
                          fetched_at=NOW - timedelta(hours=3), now=NOW)
    assert shown.amount_shown and "saved 3 h ago" in shown.text and shown.badge.is_real


def test_estimate_is_never_shown_as_a_quote():
    shown = price_display(Decimal("60"), "EUR", Provenance.ESTIMATED.value)
    assert shown.text.startswith("≈") and "estimate" in shown.text and not shown.badge.is_real


def test_missing_amount_is_not_invented():
    shown = price_display(None, "EUR", Provenance.LIVE.value)
    assert shown.text == "Price not available" and not shown.amount_shown


@pytest.mark.parametrize("seconds,text", [(10, "just now"), (600, "10 min ago"), (7200, "2 h ago"),
                                          (3 * 86400, "3 days ago")])
def test_age_text(seconds, text):
    assert age_text(NOW - timedelta(seconds=seconds), NOW) == text


def test_only_live_and_cached_live_count_as_real():
    real = {p.value for p in Provenance if badge_for(p.value).is_real}
    assert real == {"live", "cached_live"}
    assert not badge_for("model_knowledge").is_real


def test_a_full_demo_plan_exposes_no_real_looking_flight_or_hotel_price():
    graph, _, _ = make(HAPPY)
    plan = TravelPlan.model_validate(asyncio.run(start(graph))["plan"])
    assert plan.flights and plan.hotels and plan.flights.options and plan.hotels.hotels
    for flight in plan.flights.options:
        assert not price_display(flight.price, flight.currency, flight.provenance.value).amount_shown
    for rated in plan.hotels.hotels:
        shown = price_display(rated.total_price, rated.option.currency, rated.option.provenance.value)
        assert not shown.amount_shown
    badges = {b.area: b for b in data_badges(plan.data_sources)}
    assert badges["flights"].badge.kind == "demo" and badges["hotels"].badge.kind == "demo"
    assert badges["destination_notes"].badge.kind == "ai_notes"
    assert plan.budget is not None and plan.budget.contains_demo_data       # the total itself is flagged as not a quote
