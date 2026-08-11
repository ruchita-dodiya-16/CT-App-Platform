"""Unified exception hierarchy for the platform."""

from __future__ import annotations

from typing import Any, Optional


class PlatformError(Exception):
    """Base exception for all platform errors."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "PLATFORM_ERROR",
        status_code: int = 500,
        details: Optional[Any] = None,
    ):
        super().__init__(message)
        self.error_code = error_code
        self.status_code = status_code
        self.details = details


class AuthenticationError(PlatformError):
    """Authentication failure (401)."""

    def __init__(self, message: str = "Authentication required", **kwargs: Any):
        super().__init__(message, error_code="AUTH_ERROR", status_code=401, **kwargs)


class AuthorizationError(PlatformError):
    """Insufficient permissions (403)."""

    def __init__(self, message: str = "Permission denied", **kwargs: Any):
        super().__init__(message, error_code="FORBIDDEN", status_code=403, **kwargs)


class NotFoundError(PlatformError):
    """Resource not found (404)."""

    def __init__(self, resource: str = "Resource", **kwargs: Any):
        super().__init__(
            f"{resource} not found",
            error_code="NOT_FOUND",
            status_code=404,
            **kwargs,
        )


class ConflictError(PlatformError):
    """Resource conflict (409)."""

    def __init__(self, message: str = "Resource conflict", **kwargs: Any):
        super().__init__(message, error_code="CONFLICT", status_code=409, **kwargs)


class ValidationError(PlatformError):
    """Request validation failure (422)."""

    def __init__(self, message: str = "Validation error", **kwargs: Any):
        super().__init__(message, error_code="VALIDATION_ERROR", status_code=422, **kwargs)


class RateLimitError(PlatformError):
    """Rate limit exceeded (429)."""

    def __init__(self, message: str = "Rate limit exceeded", **kwargs: Any):
        super().__init__(message, error_code="RATE_LIMITED", status_code=429, **kwargs)


class ExternalServiceError(PlatformError):
    """External service failure (502)."""

    def __init__(self, service: str = "External service", **kwargs: Any):
        super().__init__(
            f"{service} unavailable",
            error_code="EXTERNAL_SERVICE_ERROR",
            status_code=502,
            **kwargs,
        )


class PluginError(PlatformError):
    """Plugin-specific error."""

    def __init__(
        self,
        plugin_id: str,
        message: str,
        *,
        error_code: str = "PLUGIN_ERROR",
        status_code: int = 500,
        **kwargs: Any,
    ):
        super().__init__(
            f"[{plugin_id}] {message}",
            error_code=error_code,
            status_code=status_code,
            **kwargs,
        )
        self.plugin_id = plugin_id


class CredentialError(PluginError):
    """Plugin credential is invalid or expired."""

    def __init__(self, plugin_id: str, reason: str = "Credential invalid"):
        super().__init__(
            plugin_id,
            reason,
            error_code="CREDENTIAL_ERROR",
            status_code=401,
        )
