"""request_text and plan_summary: what we send to the Coordinator and to chat."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.models import Trip
from app.services.chat import plan_summary
from app.services.planning import request_text

SAMPLE = json.loads((Path(__file__).resolve().parents[3] / "frontend" / "sample_data" / "sample_plan.json").read_text())


def trip(**over):
    base = dict(title="t", destination_name="Lisbon", origin="Delhi", start_date=date(2027, 3, 1),
                end_date=date(2027, 3, 3), adults=2, children=1, budget_total=Decimal("2500.50"), currency="EUR",
                preferences={"interests": ["food", "history"], "pace": "Relaxed"})
    return Trip(**{**base, **over})


def test_request_text_uses_structured_fields() -> None:
    text = request_text(trip())
    for part in ("Lisbon", "from Delhi", "2027-03-01", "2027-03-03", "2 adult(s) and 1 child(ren)", "2500.50 EUR",
                 "food, history", "Relaxed"):
        assert part in text


def test_request_text_handles_missing_and_hostile_preferences() -> None:
    text = request_text(trip(origin=None, budget_total=None, children=0,
                             preferences={"interests": "not a list", "pace": 5}))
    assert "from Delhi" not in text and "budget" not in text and "Interests" not in text and "pace" not in text
    long = request_text(trip(preferences={"interests": ["x" * 500] * 50}))
    assert len(long) < 700


def test_plan_summary_never_contains_demo_money() -> None:
    summary = plan_summary(SAMPLE)
    assert "Day 1:" in summary and "sample" in summary.lower()
    assert "Budget: not available" in summary
    for opt in SAMPLE["flights"]["options"]:
        assert str(opt["price"]["amount"]) not in summary if isinstance(opt.get("price"), dict) else True


def test_plan_summary_tolerates_an_empty_plan() -> None:
    assert plan_summary({}).startswith("Trip:")
