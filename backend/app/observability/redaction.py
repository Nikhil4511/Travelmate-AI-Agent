"""Scrubbing applied to everything sent to LangSmith.

Two layers:
- ALWAYS: secrets and personal identifiers are masked (API keys, bearer/JWT tokens, e-mail addresses, long digit runs).
- When `TRACE_REDACTION_ENABLED` (default): every free-text value becomes `[hidden:<length>]`, so a trace shows the
  structure (which agent, which prompt version, token counts, latency, errors) but not what the traveller wrote or what
  the model answered. Structural fields (roles, names, ids, finish reasons) are kept so traces stay readable.
"""

from __future__ import annotations

import re
from typing import Any

MAX_DEPTH = 12
KEEP_KEYS = frozenset({
    "role", "type", "name", "id", "lc", "model", "model_name", "finish_reason", "status", "verdict", "code", "agent",
    "node", "kind", "provenance", "prompt", "error_code", "tier", "tags", "provider", "event",
})
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-~+/=]{8,}"), "Bearer [secret]"),
    (re.compile(r"\b(?:sk|lsv2|pk|rk)[-_][A-Za-z0-9_\-]{12,}"), "[secret]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{6,}\b"), "[token]"),
    (re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"), "[email]"),
    (re.compile(r"(?<!\d)(?:\d[ -]?){12,19}(?!\d)"), "[number]"),
)


def mask(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def scrub(value: Any, *, hide_content: bool, key: str = "", depth: int = 0) -> Any:
    """Return a scrubbed copy of a JSON-like structure (never mutates the input)."""
    if depth > MAX_DEPTH:
        return "[truncated]"
    if isinstance(value, dict):
        return {k: scrub(v, hide_content=hide_content, key=str(k), depth=depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(v, hide_content=hide_content, key=key, depth=depth + 1) for v in value]
    if isinstance(value, str):
        if hide_content and key not in KEEP_KEYS:
            return f"[hidden:{len(value)}]"
        return mask(value)
    return value


def build_hooks(hide_content: bool) -> tuple[Any, Any]:
    """(hide_inputs, hide_outputs) callables for `langsmith.Client`."""
    def hide(data: Any) -> Any:
        return scrub(data, hide_content=hide_content)
    return hide, hide
