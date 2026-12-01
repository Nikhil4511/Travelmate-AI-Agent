"""Terms & Privacy page, the footer links, the CSS motion rules and the payment client."""

from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from services.api_client import ApiClient, Payment, PaymentConfig
from utils.assets import load_css

ROOT = Path(__file__).resolve().parent.parent


def _text(at: AppTest) -> str:
    return "\n".join([str(m.value) for m in at.markdown] + [str(getattr(e.proto, "body", "")) for e in at.get("html")])


def test_legal_page_has_terms_privacy_and_payments_sections() -> None:
    at = AppTest.from_file(str(ROOT / "pages/legal.py"), default_timeout=30).run()
    assert not at.exception
    body = _text(at)
    for needle in ('id="terms"', 'id="privacy"', 'id="payments"', 'href="#terms"', 'href="#privacy"',
                   "not legal advice", "[CONTACT EMAIL]", "Last updated"):
        assert needle in body, needle
    assert "No real" in body and "money" in body        # test-mode payments are described honestly


def test_app_registers_the_legal_page_for_visitors() -> None:
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert '"pages/legal.py", "Terms & Privacy", "terms-privacy"' in source
    assert "pages/payment_done.py" in source


def test_footer_and_sign_in_link_to_the_legal_page() -> None:
    assert 'page_link("pages/legal.py"' in (ROOT / "components/shell.py").read_text(encoding="utf-8")
    assert 'page_link("pages/legal.py"' in (ROOT / "pages/auth.py").read_text(encoding="utf-8")


def test_motion_css_is_loaded_small_and_respects_reduced_motion() -> None:
    css = load_css()
    motion = (ROOT / "static/css/motion.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion: no-preference" in motion and "--mo-ease" in css
    assert len(motion.encode()) < 15_000
    # every keyframe animation lives inside the no-preference block
    outside = motion.split("@media (prefers-reduced-motion: no-preference)")[0]
    assert "animation:" not in outside and "@keyframes" not in outside


def _client(handler) -> ApiClient:
    return ApiClient("http://api.test", 5.0, transport=httpx.MockTransport(handler))


def test_payment_client_parses_config_and_payment() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/payments/config":
            return httpx.Response(200, json={"enabled": True, "provider": "razorpay", "mode": "test",
                                             "max_amount_inr": 500000})
        if request.url.path == "/payments/links":
            return httpx.Response(201, json={"reference": "TM-1", "amount_inr": 1000.0, "currency": "INR",
                                             "description": "x", "status": "created", "mode": "test",
                                             "pay_url": "https://rzp.test/i/1"})
        return httpx.Response(200, json={"reference": "TM-1", "amount_inr": 1000.0, "status": "paid", "mode": "test"})

    c = _client(handler)
    assert c.payment_config() == PaymentConfig(enabled=True, provider="razorpay", mode="test", max_amount_inr=500000)
    made = c.create_payment(1000, "Test payment")
    assert isinstance(made, Payment) and made.pay_url.startswith("https://rzp.test")
    assert c.refresh_payment("TM-1").status == "paid"


@pytest.mark.parametrize("page", ["checkout"])
def test_checkout_renders_in_preview_and_says_test_mode_not_real(page: str) -> None:
    at = AppTest.from_file(str(ROOT / f"pages/{page}.py"), default_timeout=30)
    at.session_state["tm_preview"] = True
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert "Test payment" in " ".join(t.label for t in at.tabs)
