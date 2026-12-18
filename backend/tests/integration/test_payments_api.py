"""Payments API with a fake provider: no network, no real money."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass

import pytest

pytestmark = pytest.mark.integration


@dataclass
class Link:
    link_id: str
    short_url: str


@dataclass
class State:
    status: str
    payment_id: str | None


class FakeProvider:
    name, mode = "razorpay", "test"

    def __init__(self) -> None:
        self.n, self.state = 0, State("created", None)

    async def create_link(self, **kw):
        self.n += 1
        assert kw["amount_paise"] % 100 == 0 and kw["callback_url"].endswith("/payment-done")
        return Link(f"plink_{self.n}", f"https://rzp.test/i/{self.n}")

    async def link_status(self, link_id):
        return self.state

    def verify_webhook(self, body: bytes, signature: str) -> bool:
        return hmac.compare_digest(hmac.new(b"wh", body, hashlib.sha256).hexdigest(), signature)


BODY = {"amount_inr": 2500, "description": "Goa trip (test)"}


async def test_disabled_by_default(api):
    h = await api.signed_in()
    cfg = (await api.client.get("/payments/config", headers=h)).json()
    assert cfg["enabled"] is False and cfg["mode"] == "none"
    res = await api.client.post("/payments/links", json=BODY, headers=h)
    assert res.status_code == 503


async def test_create_refresh_and_list(api):
    api.app.state.payments = FakeProvider()
    h = await api.signed_in()
    assert (await api.client.get("/payments/config", headers=h)).json()["mode"] == "test"
    made = await api.client.post("/payments/links", json=BODY, headers=h)
    assert made.status_code == 201, made.text
    out = made.json()
    assert out["status"] == "created" and out["amount_inr"] == 2500 and out["pay_url"].startswith("https://rzp.test/")
    api.app.state.payments.state = State("paid", "pay_77")
    paid = (await api.client.post(f"/payments/{out['reference']}/refresh", headers=h)).json()
    assert paid["status"] == "paid" and paid["paid_at"]
    api.app.state.payments.state = State("expired", None)       # a paid payment never goes backwards
    again = (await api.client.post(f"/payments/{out['reference']}/refresh", headers=h)).json()
    assert again["status"] == "paid"
    listed = (await api.client.get("/payments", headers=h)).json()
    assert [p["reference"] for p in listed] == [out["reference"]]


async def test_other_user_cannot_refresh_or_see(api):
    api.app.state.payments = FakeProvider()
    owner = await api.signed_in("owner@example.com")
    other = await api.signed_in("other@example.com")
    ref = (await api.client.post("/payments/links", json=BODY, headers=owner)).json()["reference"]
    assert (await api.client.post(f"/payments/{ref}/refresh", headers=other)).status_code == 403
    assert (await api.client.get("/payments", headers=other)).json() == []
    assert (await api.client.post("/payments/TM-NOPE/refresh", headers=owner)).status_code == 404


async def test_amount_and_trip_validation(api):
    api.app.state.payments = FakeProvider()
    h = await api.signed_in()
    assert (await api.client.post("/payments/links", json={**BODY, "amount_inr": 0}, headers=h)).status_code == 422
    too_big = api.app.state.settings.payment_max_amount_inr + 1
    assert (await api.client.post("/payments/links", json={**BODY, "amount_inr": too_big}, headers=h)).status_code == 422
    missing = {**BODY, "trip_id": "00000000-0000-0000-0000-000000000001"}
    assert (await api.client.post("/payments/links", json=missing, headers=h)).status_code == 404


async def test_requires_sign_in(api):
    assert (await api.client.post("/payments/links", json=BODY)).status_code == 401


async def test_webhook_needs_valid_signature_and_marks_paid(api):
    api.app.state.payments = FakeProvider()
    h = await api.signed_in()
    out = (await api.client.post("/payments/links", json=BODY, headers=h)).json()
    event = {"event": "payment_link.paid", "payload": {
        "payment_link": {"entity": {"id": "plink_1", "status": "paid"}},
        "payment": {"entity": {"id": "pay_5"}}}}
    raw = json.dumps(event).encode()
    bad = await api.client.post("/payments/webhook", content=raw, headers={"X-Razorpay-Signature": "0" * 64})
    assert bad.status_code == 403
    sig = hmac.new(b"wh", raw, hashlib.sha256).hexdigest()
    ok = await api.client.post("/payments/webhook", content=raw, headers={"X-Razorpay-Signature": sig})
    assert ok.status_code == 200
    mine = (await api.client.get("/payments", headers=h)).json()
    assert mine[0]["reference"] == out["reference"] and mine[0]["status"] == "paid"
    junk = b'{"event":"other"}'
    jsig = hmac.new(b"wh", junk, hashlib.sha256).hexdigest()
    assert (await api.client.post("/payments/webhook", content=junk,
                                  headers={"X-Razorpay-Signature": jsig})).status_code == 200
