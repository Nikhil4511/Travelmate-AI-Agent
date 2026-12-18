"""Payments in provider TEST mode: create a pay link, check its status, receive the provider's webhook."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import current_auth
from app.api.dependencies.db import get_db
from app.core.exceptions import AppValidationError, NotFound, PermissionDenied, ServiceUnavailable
from app.core.logging import get_logger
from app.models import Payment, Trip
from app.schemas.payments import PaymentConfig, PaymentIn, PaymentOut
from app.services.auth import AuthContext
from app.services.payments.razorpay import map_status

logger = get_logger(__name__)
router = APIRouter(prefix="/payments", tags=["payments"])
_ctx = Depends(current_auth)
_db = Depends(get_db)
LINKS_PER_HOUR = 20
LINK_LIFETIME_SECONDS = 24 * 3600


def _out(row: Payment) -> PaymentOut:
    return PaymentOut(reference=row.reference, amount_inr=row.amount_paise / 100, currency=row.currency,
                      description=row.description, status=row.status, mode=row.mode, pay_url=row.pay_url,
                      created_at=row.created_at, paid_at=row.paid_at)


def _provider(request: Request) -> Any:
    provider = getattr(request.app.state, "payments", None)
    if provider is None:
        raise ServiceUnavailable("Test payments are not set up on this server.")
    return provider


def _apply(row: Payment, status: str, payment_id: str | None) -> None:
    """Move a payment forward. A paid payment never goes backwards."""
    if row.status == "paid":
        return
    row.status = status
    if payment_id:
        row.provider_payment_id = payment_id
    if status == "paid":
        row.paid_at = datetime.now(UTC)


@router.get("/config", response_model=PaymentConfig)
async def payment_config(request: Request, ctx: AuthContext = _ctx) -> PaymentConfig:
    settings = request.app.state.settings
    provider = getattr(request.app.state, "payments", None)
    return PaymentConfig(enabled=provider is not None, provider=settings.payment_provider,
                         mode=getattr(provider, "mode", "none"), max_amount_inr=settings.payment_max_amount_inr)


@router.post("/links", response_model=PaymentOut, status_code=201)
async def create_link(body: PaymentIn, request: Request, ctx: AuthContext = _ctx,
                      db: AsyncSession = _db) -> PaymentOut:
    provider = _provider(request)
    settings = request.app.state.settings
    if body.amount_inr > settings.payment_max_amount_inr:
        raise AppValidationError(f"The amount can be at most {settings.payment_max_amount_inr} rupees.")
    await request.app.state.rate_limiter.check(f"pay-link:{ctx.user.id}", limit=LINKS_PER_HOUR, window_seconds=3600)
    if body.trip_id is not None:
        owned = (await db.execute(select(Trip.id).where(Trip.id == body.trip_id,
                                                        Trip.user_id == ctx.user.id))).scalar_one_or_none()
        if owned is None:
            raise NotFound("Trip not found.")
    reference = "TM-" + uuid.uuid4().hex[:16].upper()
    row = Payment(user_id=ctx.user.id, trip_id=body.trip_id, reference=reference, amount_paise=body.amount_inr * 100,
                  currency="INR", description=body.description.strip(), provider=provider.name, mode=provider.mode)
    callback = settings.app_base_url.rstrip("/") + "/payment-done"
    link = await provider.create_link(reference=reference, amount_paise=row.amount_paise, currency="INR",
                                      description=row.description, callback_url=callback,
                                      expires_at=int(time.time()) + LINK_LIFETIME_SECONDS)
    row.provider_link_id, row.pay_url = link.link_id, link.short_url
    db.add(row)
    await db.commit()
    await db.refresh(row)
    logger.info("payment_link_created", reference=reference, mode=row.mode)
    return _out(row)


@router.get("", response_model=list[PaymentOut])
async def my_payments(ctx: AuthContext = _ctx, db: AsyncSession = _db) -> list[PaymentOut]:
    rows = (await db.execute(select(Payment).where(Payment.user_id == ctx.user.id)
                             .order_by(Payment.created_at.desc()).limit(50))).scalars().all()
    return [_out(r) for r in rows]


@router.post("/{reference}/refresh", response_model=PaymentOut)
async def refresh(reference: str, request: Request, ctx: AuthContext = _ctx, db: AsyncSession = _db) -> PaymentOut:
    """Ask the provider for the current status. The browser's word is never used."""
    row = (await db.execute(select(Payment).where(Payment.reference == reference))).scalar_one_or_none()
    if row is None:
        raise NotFound("Payment not found.")
    if row.user_id != ctx.user.id:
        raise PermissionDenied()
    if row.status != "paid" and row.provider_link_id:
        provider = _provider(request)
        state = await provider.link_status(row.provider_link_id)
        _apply(row, state.status, state.payment_id)
        await db.commit()
        await db.refresh(row)
    return _out(row)


@router.post("/webhook")
async def webhook(request: Request, db: AsyncSession = _db) -> dict[str, bool]:
    """The provider calls this. Accepted only with a valid HMAC signature over the raw body."""
    provider = _provider(request)
    raw = await request.body()
    if not provider.verify_webhook(raw, request.headers.get("X-Razorpay-Signature", "")):
        raise PermissionDenied("Invalid signature.")
    try:
        event = json.loads(raw)
        link = event["payload"]["payment_link"]["entity"]
        link_id = str(link["id"])
        status = map_status(link.get("status"))
        payment = (event["payload"].get("payment") or {}).get("entity") or {}
    except (ValueError, KeyError, TypeError):
        return {"ok": True}            # a valid signature on an event we do not use: acknowledge and ignore
    row = (await db.execute(select(Payment).where(Payment.provider_link_id == link_id))).scalar_one_or_none()
    if row is not None:
        _apply(row, status, str(payment["id"]) if payment.get("id") else None)
        await db.commit()
    return {"ok": True}
