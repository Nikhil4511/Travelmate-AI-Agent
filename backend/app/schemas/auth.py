"""Request/response models for authentication. Responses never include password hashes or token hashes."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import StrictRequest

# Schema-level cap is generous on purpose; the real policy (12..128) lives in core.security.
_PASSWORD = Field(min_length=1, max_length=1024, repr=False)


class _Strict(StrictRequest):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class RegisterRequest(_Strict):
    email: str = Field(min_length=3, max_length=320)
    password: str = _PASSWORD
    display_name: str | None = Field(default=None, max_length=80)


class LoginRequest(_Strict):
    email: str = Field(min_length=1, max_length=320)
    password: str = _PASSWORD


class ChangePasswordRequest(_Strict):
    current_password: str = _PASSWORD
    new_password: str = _PASSWORD


class ForgotPasswordRequest(_Strict):
    email: str = Field(min_length=1, max_length=320)


class ResetPasswordRequest(_Strict):
    token: str = Field(min_length=20, max_length=200, repr=False)
    new_password: str = _PASSWORD


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    display_name: str | None
    role: str
    created_at: datetime


class SessionOut(BaseModel):
    session_token: str = Field(repr=False)
    idle_expires_at: datetime
    absolute_expires_at: datetime
    user: UserOut


class MessageOut(BaseModel):
    message: str
