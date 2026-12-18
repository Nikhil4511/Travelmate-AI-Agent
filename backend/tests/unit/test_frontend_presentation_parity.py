"""The frontend mirror of the presentation rules must behave exactly like the backend module."""

import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app.schemas import presentation as backend
from app.schemas.agents import TravelPlan

FRONTEND = Path(__file__).resolve().parents[3] / "frontend"


def _load_mirror():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("fe_presentation", FRONTEND / "utils" / "presentation.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


mirror = _load_mirror()
PROVENANCES = ["live", "cached_live", "estimated", "demo", "model_knowledge", "bogus", ""]


def test_demo_text_identical() -> None:
    assert mirror.DEMO_PRICE_TEXT == backend.DEMO_PRICE_TEXT


@pytest.mark.parametrize("prov", PROVENANCES)
def test_badges_identical(prov: str) -> None:
    b, m = backend.badge_for(prov), mirror.badge_for(prov)
    assert (b.kind, b.label) == (m.kind, m.label)


NOW = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize("prov", PROVENANCES)
@pytest.mark.parametrize("amount", [Decimal("10.00"), Decimal("0"), Decimal("1234.5"), None])
@pytest.mark.parametrize("age", [None, timedelta(seconds=30), timedelta(minutes=20), timedelta(hours=5),
                                 timedelta(days=4)])
def test_price_text_identical(prov: str, amount: Decimal | None, age: timedelta | None) -> None:
    fetched = NOW - age if age is not None else None
    b = backend.price_display(amount, "EUR", prov, fetched_at=fetched, now=NOW)
    m = mirror.price_display(amount, "EUR", prov, fetched_at=fetched, now=NOW)
    assert (b.text, b.amount_shown) == (m.text, m.amount_shown)


def test_sample_plan_validates_against_schema() -> None:
    data = json.loads((FRONTEND / "sample_data" / "sample_plan.json").read_text())
    TravelPlan.model_validate(data)
