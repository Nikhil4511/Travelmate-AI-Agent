from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class PaymentConfig(BaseModel):
    enabled: bool
    provider: str
    mode: str                 # always "test" when enabled: live keys are refused
    max_amount_inr: int


class PaymentIn(BaseModel):
    amount_inr: int = Field(ge=1, le=10_000_000, description="Whole rupees")
    description: str = Field(min_length=3, max_length=200)
    trip_id: uuid.UUID | None = None


class PaymentOut(BaseModel):
    reference: str
    amount_inr: float
    currency: str
    description: str
    status: str
    mode: str
    pay_url: str | None
    created_at: datetime
    paid_at: datetime | None
