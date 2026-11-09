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
    status_code = 502
    error_code = "llm_error"
    default_message = "The AI service failed to respond."


class LLMRateLimit(LLMError):
    status_code = 503
    error_code = "llm_rate_limited"


class LLMTimeout(LLMError):
    status_code = 504
    error_code = "llm_timeout"


class LLMInvalidOutput(LLMError):
    error_code = "llm_invalid_output"


class LLMAuthError(LLMError):
    error_code = "llm_auth_error"


class WorkflowError(AppError):
    error_code = "workflow_error"
    default_message = "The planning workflow failed."
