"""Translate provider (openai SDK) exceptions into our typed LLMError hierarchy.

Provider messages are NEVER copied into the user-facing message (they can echo request content or key
fragments). Only the HTTP status and provider error code are kept, for logs.
"""

from __future__ import annotations

import openai

from app.core.exceptions import (
    LLMAuthError,
    LLMContentFilter,
    LLMError,
    LLMInvalidOutput,
    LLMQuotaError,
    LLMRateLimit,
    LLMTimeout,
    LLMUnavailable,
)


def _code(exc: openai.APIStatusError) -> str:
    body = exc.body if isinstance(exc.body, dict) else {}
    inner = body.get("error", body)
    value = inner.get("code") if isinstance(inner, dict) else None
    return str(value) if value else ""


def map_provider_error(exc: BaseException) -> LLMError:
    """Return the typed error for `exc`. Already-typed errors pass through unchanged."""
    if isinstance(exc, LLMError):
        return exc
    # Order matters: APITimeoutError subclasses APIConnectionError, and the status errors subclass APIStatusError.
    if isinstance(exc, openai.APITimeoutError):
        return LLMTimeout()
    if isinstance(exc, openai.APIConnectionError):
        return LLMUnavailable()
    if isinstance(exc, openai.RateLimitError):
        if _code(exc) == "insufficient_quota":
            return LLMQuotaError()
        return LLMRateLimit()
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return LLMAuthError()
    if isinstance(exc, openai.ContentFilterFinishReasonError):
        return LLMContentFilter()
    if isinstance(exc, openai.LengthFinishReasonError):
        return LLMInvalidOutput("The AI answer was cut off before it finished.")
    if isinstance(exc, openai.BadRequestError):
        if _code(exc) in {"content_filter", "content_policy_violation"}:
            return LLMContentFilter()
        return LLMError()  # our request was malformed: a bug, retrying cannot help
    if isinstance(exc, openai.InternalServerError):
        return LLMUnavailable()
    if isinstance(exc, openai.APIStatusError):
        return LLMUnavailable() if exc.status_code >= 500 else LLMError()
    if isinstance(exc, openai.OpenAIError):
        return LLMError()
    if isinstance(exc, TimeoutError):
        return LLMTimeout()
    raise exc  # not ours to translate: programming errors must stay visible


def log_fields(exc: BaseException) -> dict[str, object]:
    """Safe diagnostic fields for logging a provider failure (no message text)."""
    fields: dict[str, object] = {"exception": type(exc).__name__}
    if isinstance(exc, openai.APIStatusError):
        fields["status"] = exc.status_code
        fields["provider_code"] = _code(exc)
    return fields
