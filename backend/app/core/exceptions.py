"""Typed application exceptions.

Each carries a stable `error_code` and HTTP status. `message` is safe to show users;
`details` is an optional structured, non-sensitive payload included in the response.
Internal diagnostics belong in logs, never in either field.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    status_code: int = 500
    error_code: str = "internal_error"
    default_message: str = "An unexpected error occurred."

    def __init__(self, message: str | None = None, *, details: dict[str, Any] | None = None) -> None:
        self.message = message or self.default_message
        self.details = details
        super().__init__(self.message)


class ConfigError(AppError):
    error_code = "config_error"
    default_message = "The application is misconfigured."


class AppValidationError(AppError):
    status_code = 422
    error_code = "validation_error"
    default_message = "The request contains invalid data."


class OutsideIndia(AppValidationError):
    error_code = "outside_india"
    default_message = "I plan trips in India only."


class AuthError(AppError):
    status_code = 401
    error_code = "authentication_failed"
    default_message = "Authentication failed."


class PermissionDenied(AppError):
    status_code = 403
    error_code = "permission_denied"
    default_message = "You do not have permission to do that."


class NotFound(AppError):
    status_code = 404
    error_code = "not_found"
    default_message = "The requested resource was not found."


class ConflictError(AppError):
    status_code = 409
    error_code = "conflict"
    default_message = "The request conflicts with existing data."


class RateLimited(AppError):
    status_code = 429
    error_code = "rate_limited"
    default_message = "Too many requests. Please try again later."


class ServiceUnavailable(AppError):
    status_code = 503
    error_code = "service_unavailable"
    default_message = "A required service is temporarily unavailable."


class ProviderError(AppError):
    status_code = 502
    error_code = "provider_error"
    default_message = "An external data provider failed."


class ProviderTimeout(ProviderError):
    status_code = 504
    error_code = "provider_timeout"
    default_message = "An external data provider timed out."


class ProviderRateLimited(ProviderError):
    status_code = 503
    error_code = "provider_rate_limited"
    default_message = "An external data provider is rate limiting requests."


class ProviderSchemaError(ProviderError):
    error_code = "provider_schema_error"
    default_message = "An external data provider returned an unexpected response."


class ProviderAuthError(ProviderError):
    error_code = "provider_auth_error"
    default_message = "Access to an external data provider was refused."


class LLMError(AppError):
    """Base for AI-service failures. `retryable` says whether repeating the SAME call may succeed."""

    status_code = 502
    error_code = "llm_error"
    default_message = "The AI service failed to respond."
    retryable = False


class LLMRateLimit(LLMError):
    status_code = 503
    error_code = "llm_rate_limited"
    default_message = "The AI service is busy. Please try again shortly."
    retryable = True


class LLMTimeout(LLMError):
    status_code = 504
    error_code = "llm_timeout"
    default_message = "The AI service took too long to respond."
    retryable = True


class LLMUnavailable(LLMError):
    """Network failure or provider 5xx: usually transient."""

    status_code = 503
    error_code = "llm_unavailable"
    default_message = "The AI service is temporarily unavailable."
    retryable = True


class LLMInvalidOutput(LLMError):
    error_code = "llm_invalid_output"
    default_message = "The AI service returned an answer that could not be used."


class LLMAuthError(LLMError):
    """Bad/revoked key or no permission. An operator problem: never shown to users in detail, never retried."""

    error_code = "llm_auth_error"
    default_message = "The AI service is not configured correctly."


class LLMQuotaError(LLMError):
    status_code = 503
    error_code = "llm_quota_exceeded"
    default_message = "The AI service quota has been exhausted."


class LLMContentFilter(LLMError):
    status_code = 422
    error_code = "llm_content_filtered"
    default_message = "The AI service declined to process this request."


class LLMBudgetExceeded(LLMError):
    status_code = 429
    error_code = "llm_budget_exceeded"
    default_message = "This request used up its AI usage budget."


class LLMDisabled(LLMError):
    status_code = 503
    error_code = "llm_disabled"
    default_message = "AI features are not enabled."


class WorkflowError(AppError):
    error_code = "workflow_error"
    default_message = "The planning workflow failed."
