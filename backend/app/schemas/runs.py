"""Planning-run and chat request/response models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import StrictRequest


class _Strict(StrictRequest):
    pass


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trip_id: uuid.UUID
    status: str
    plan_status: str | None = None
    questions: list[str] = []
    warnings: list[str] = []
    reason: str | None = None
    revision_count: int = 0
    started_at: datetime
    finished_at: datetime | None = None


class RunDetail(RunOut):
    plan: dict[str, Any] | None = None


class PlanOut(BaseModel):
    run_id: uuid.UUID
    plan_status: str | None
    plan: dict[str, Any]


class AnswerIn(_Strict):
    answer: str = Field(min_length=1, max_length=2_000)


class ChatIn(_Strict):
    message: str = Field(min_length=1, max_length=4_000)


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: str
    content: str
    created_at: datetime


class ChatTurn(BaseModel):
    user: MessageOut
    assistant: MessageOut
