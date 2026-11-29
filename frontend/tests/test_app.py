"""Render the real Streamlit pages with AppTest (no browser, no backend)."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
PLAN_PAGES = ["workspace", "explorer", "flights_hotels", "checkout", "itinerary", "trip_map", "budget", "chat"]


def run(path: str, *, preview: bool = False) -> AppTest:
    at = AppTest.from_file(str(ROOT / path), default_timeout=30)
    if preview:
        at.session_state["tm_preview"] = True
    at.run()
    return at


def text(at: AppTest) -> str:
    html_bodies = [str(getattr(e.proto, "body", "")) for e in at.get("html")]
    return "\n".join([str(m.value) for m in at.markdown] + html_bodies)


def test_router_shows_landing_to_visitors() -> None:
    at = run("app.py")
    assert not at.exception
    assert "TravelMate" in text(at)


@pytest.mark.parametrize("page", PLAN_PAGES)
def test_plan_pages_render_sample_in_preview(page: str) -> None:
    at = run(f"pages/{page}.py", preview=True)
    assert not at.exception, [e.value for e in at.exception]


@pytest.mark.parametrize("page", PLAN_PAGES)
def test_plan_pages_blocked_without_access(page: str) -> None:
    at = run(f"pages/{page}.py")
    assert not at.exception
    assert "Sample data" not in text(at)


def test_budget_never_shows_demo_line_amounts() -> None:
    at = run("pages/budget.py", preview=True)
    body = text(at)
    assert "Sample data (not a real price)" in body
    assert "700.00 EUR" not in body


def test_flights_hide_demo_prices() -> None:
    at = run("pages/flights_hotels.py", preview=True)
    assert "700" not in text(at).replace("2027", "")


def test_no_page_offers_a_sample_trip() -> None:
    at = run("pages/landing.py")
    assert not at.exception
    assert all("sample" not in str(b.label).lower() for b in at.button)
    assert "sample" not in text(at).lower()


@pytest.mark.parametrize("page", ["dashboard", "create_trip", "saved_trips", "profile", "admin"])
def test_member_pages_stop_quietly_when_signed_out(page: str) -> None:
    at = run(f"pages/{page}.py")
    assert not at.exception


def test_checkout_is_demo_only_and_real_payment_disabled() -> None:
    at = run("pages/checkout.py", preview=True)
    assert not at.exception
    def page_html() -> str:
        return "\n".join(str(e.value) for e in at.get("html"))

    assert "Booking is not live yet" in page_html()
    real = [b for b in at.button if "not available" in str(b.label)]
    assert real and all(b.disabled for b in real)
    next(b for b in at.button if b.label == "Run demo checkout").click().run()
    out = page_html()
    assert "not a real booking" in out and "DEMO-" in out
    assert not at.text_input   # never asks for card numbers or credentials


def test_community_page_renders_for_visitors_without_posting() -> None:
    at = run("pages/community.py")
    assert not at.exception, [e.value for e in at.exception]
    assert "Community" in text(at) or any("Community" in str(h.value) for h in at.get("html"))
    assert not at.button  # no post form for signed-out visitors


def test_guide_page_explains_the_ways_to_plan() -> None:
    at = run("pages/guide.py")
    assert not at.exception
    assert "4 ways to start" in text(at) and "Round trip" in text(at)
