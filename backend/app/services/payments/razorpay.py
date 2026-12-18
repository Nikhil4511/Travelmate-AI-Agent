"""Razorpay Payment Links in TEST mode.

A payment link is a page hosted by Razorpay: the user pays there, so card details never touch TravelMate. Only
`rzp_test_` keys are accepted (config.py), so no real money can move. Money-free by construction.

Status is learned two ways: the user presses "Check status" (we ask Razorpay), and Razorpay's webhook (we verify its
HMAC signature). Neither trusts anything the browser sends.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

from app.core.exceptions import ProviderSchemaError
from app.services.external import ExternalApiClient

API = "https://api.razorpay.com/v1"
STATUS_MAP = {"paid": "paid", "expired": "expired", "cancelled": "cancelled"}


@dataclass(frozen=True)
class LinkResult:
    link_id: str
    short_url: str


@dataclass(frozen=True)
class LinkStatus:
    status: str              # created | paid | expired | cancelled
    payment_id: str | None


def map_status(raw: object) -> str:
    return STATUS_MAP.get(str(raw), "created")


class RazorpayPayments:
    name = "razorpay"
    mode = "test"

    def __init__(self, client: ExternalApiClient, *, key_id: str, key_secret: str, webhook_secret: str) -> None:
        self._client = client
        self._key_secret = key_secret.encode()
        self._webhook_secret = webhook_secret.encode()
        token = base64.b64encode(f"{key_id}:{key_secret}".encode()).decode()
        self._headers = {"Authorization": f"Basic {token}"}

    async def create_link(self, *, reference: str, amount_paise: int, currency: str, description: str,
                          callback_url: str, expires_at: int) -> LinkResult:
        body = {"amount": amount_paise, "currency": currency, "description": description[:2000],
                "reference_id": reference, "callback_url": callback_url, "callback_method": "get",
                "expire_by": expires_at, "notify": {"sms": False, "email": False}}
        data = await self._client.post_body(f"{API}/payment_links", json=body, headers=self._headers)
        try:
            return LinkResult(link_id=str(data["id"]), short_url=str(data["short_url"]))
        except (KeyError, TypeError) as exc:
            raise ProviderSchemaError() from exc

    async def link_status(self, link_id: str) -> LinkStatus:
        data: Any = await self._client.get_json(f"{API}/payment_links/{link_id}", headers=self._headers)
        try:
            status = map_status(data["status"])
        except (KeyError, TypeError) as exc:
            raise ProviderSchemaError() from exc
        payment_id = None
        for item in (data.get("payments") or []):
            if isinstance(item, dict) and item.get("status") in ("captured", "paid") and item.get("payment_id"):
                payment_id = str(item["payment_id"])
        return LinkStatus(status=status, payment_id=payment_id)

    def verify_webhook(self, body: bytes, signature: str) -> bool:
        expected = hmac.new(self._webhook_secret, body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature or "")
