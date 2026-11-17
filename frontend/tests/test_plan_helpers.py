"""View helpers over the bundled sample plan, and the presentation rules."""

import json
from pathlib import Path

from services import plan as P
from utils.presentation import DEMO_PRICE_TEXT, badge_for, price_display

PLAN = json.loads((Path(__file__).resolve().parent.parent / "sample_data" / "sample_plan.json").read_text())


def test_demo_prices_are_withheld() -> None:
    for f in P.flight_rows(PLAN):
        assert f.price_text == DEMO_PRICE_TEXT
    for h in P.hotel_rows(PLAN):
        assert h.total_text == DEMO_PRICE_TEXT and h.per_night_text == DEMO_PRICE_TEXT


def test_sort_price_not_displayed_but_available() -> None:
    assert any(f.sort_price > 0 for f in P.flight_rows(PLAN))


def test_unknown_provenance_fails_closed() -> None:
    assert badge_for("whatever").kind == "demo"
    assert price_display("10.00", "EUR", "whatever").text == DEMO_PRICE_TEXT


def test_itinerary_resolves_places_and_dates() -> None:
    days = P.itinerary_days(PLAN)
    assert [d["number"] for d in days] == [1, 2, 3]
    assert days[0]["date"] is not None
    assert all(a["place"] for a in days[0]["activities"])


def test_agent_board_marks_missing_sections() -> None:
    broken = {k: v for k, v in PLAN.items() if k != "weather"}
    tiles = {t["name"]: t for t in P.agent_board(broken)}
    assert tiles["Weather"]["label"] == "Missing"
    assert tiles["Flights"]["label"] == "Done"


def test_weather_labels_climate_as_not_forecast() -> None:
    assert any("not a forecast" in d["kind"] for d in P.weather_days(PLAN))


def test_review_summary_explains_blocked_in_plain_words():
    review = {"verdict": "blocked", "checks_run": ["itinerary_present"], "issues": [
        {"severity": "warning", "code": "DEMO_DATA", "message": "flights are sample data"},
        {"severity": "error", "code": "NO_ITINERARY", "message": "no itinerary was produced"},
        {"severity": "error", "code": "SOMETHING_NEW", "message": "odd thing"}]}
    out = P.review_summary(review)
    assert out["headline"] == "Blocked" and "cannot be finished" in out["explanation"]
    assert [i["code"] for i in out["items"]] == ["NO_ITINERARY", "SOMETHING_NEW", "DEMO_DATA"]   # errors first
    assert "worker" in out["items"][0]["fix"] and out["items"][1]["meaning"] == "odd thing"
    assert P.review_summary(None)["headline"] == "Not reviewed"
    assert P.review_summary({"verdict": "approve", "issues": []})["headline"] == "Approved"
