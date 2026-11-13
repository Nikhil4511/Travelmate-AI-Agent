"""Shared base for every REQUEST model: unknown fields are errors and control characters are refused.

A NUL byte makes PostgreSQL reject the INSERT (an unhandled 500), and other control characters (bidi overrides, escape
codes) can hide text or forge lines in logs and prompts. Newline, carriage return and tab stay allowed in free text.
"""

from __future__ import annotations

import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator

_ALLOWED = {"\n", "\r", "\t"}
_BIDI = {chr(code) for code in (0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069)}


def _bad(text: str) -> bool:
    return any((unicodedata.category(ch) == "Cc" and ch not in _ALLOWED) or ch in _BIDI for ch in text)


MAX_DEPTH = 32


def check_no_control_chars(value: Any, depth: int = 0) -> Any:
    if depth > MAX_DEPTH:
        raise ValueError("is nested too deeply")
    if isinstance(value, str):
        if _bad(value):
            raise ValueError("must not contain control characters")
    elif isinstance(value, dict):
        for key, item in value.items():
            check_no_control_chars(key, depth + 1)
            check_no_control_chars(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            check_no_control_chars(item, depth + 1)
    return value


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _no_control_characters(cls, data: Any) -> Any:
        return check_no_control_chars(data)
