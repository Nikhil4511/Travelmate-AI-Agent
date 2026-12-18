"""Payment provider helpers and the rule that live keys are refused."""

from __future__ import annotations

import hashlib
import hmac

from app.services.payments.razorpay import RazorpayPayments, map_status
from tests.conftest import make_settings


class FakeClient:
    def __init__(self, post=None, get=None) -> None:
        self.post, self.get, self.calls = post, get, []

    async def post_body(self, url, *, json, headers=None):
        self.calls.append(("POST", url, json, headers))
        return self.post

    async def get_json(self, url, *, params=None, headers=None):
        self.calls.append(("GET", url, None, headers))
        return self.get


def provider(client) -> RazorpayPayments:
    return RazorpayPayments(client, key_id="rzp_test_abc", key_secret="s3cret", webhook_secret="whsec")


def test_status_mapping_defaults_to_created():
    assert [map_status(x) for x in ("paid", "expired", "cancelled", "created", "partially_paid", None)] == [
        "paid", "expired", "cancelled", "created", "created", "created"]


def test_webhook_signature_valid_and_invalid():
    p = provider(FakeClient())
    body = b'{"event":"payment_link.paid"}'
    good = hmac.new(b"whsec", body, hashlib.sha256).hexdigest()
    assert p.verify_webhook(body, good) is True
    assert p.verify_webhook(body, "0" * 64) is False
    assert p.verify_webhook(body, "") is False
    assert p.verify_webhook(body + b" ", good) is False


async def test_create_link_sends_basic_auth_and_expected_body():
    client = FakeClient(post={"id": "plink_1", "short_url": "https://rzp.io/i/abc"})
    link = await provider(client).create_link(reference="TM-1", amount_paise=250000, currency="INR",
                                              description="Trip", callback_url="https://app/payment-done",
                                              expires_at=1_900_000_000)
    assert (link.link_id, link.short_url) == ("plink_1", "https://rzp.io/i/abc")
    _, url, body, headers = client.calls[0]
    assert url.endswith("/payment_links") and headers["Authorization"].startswith("Basic ")
    assert body["amount"] == 250000 and body["reference_id"] == "TM-1" and body["currency"] == "INR"
    assert "s3cret" not in repr(body)


async def test_link_status_reads_paid_payment_id():
    client = FakeClient(get={"status": "paid", "payments": [{"payment_id": "pay_9", "status": "captured"}]})
    state = await provider(client).link_status("plink_1")
    assert (state.status, state.payment_id) == ("paid", "pay_9")


def test_live_key_is_refused_and_missing_keys_are_listed():
    live = make_settings(payment_provider="razorpay", razorpay_key_id="rzp_live_abc", razorpay_key_secret="x",
                         razorpay_webhook_secret="y")
    assert any("TEST key" in p for p in live.problems())
    empty = make_settings(payment_provider="razorpay")
    text = " ".join(empty.problems())
    assert "RAZORPAY_KEY_ID" in text and "RAZORPAY_KEY_SECRET" in text and "RAZORPAY_WEBHOOK_SECRET" in text
    ok = make_settings(payment_provider="razorpay", razorpay_key_id="rzp_test_abc", razorpay_key_secret="x",
                       razorpay_webhook_secret="y")
    assert not [p for p in ok.problems() if "RAZORPAY" in p]


def test_demo_is_the_default():
    assert make_settings().payment_provider == "demo"
