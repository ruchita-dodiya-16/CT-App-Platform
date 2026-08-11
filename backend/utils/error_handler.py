"""
Error Handler Utility - User-friendly error message handling.

Provides functions to convert technical errors into user-friendly messages
that don't expose sensitive information like API keys, internal paths, etc.
"""

import logging
import re
from typing import Tuple

logger = logging.getLogger(__name__)

# Error patterns and their user-friendly messages
ERROR_PATTERNS = [
    # API Key errors
    (
        r"Invalid API key",
        "SERVICE_AUTH_ERROR",
        "Unable to connect to the AI service. Please contact your administrator.",
    ),
    (
        r"API key.*invalid",
        "SERVICE_AUTH_ERROR",
        "Unable to connect to the AI service. Please contact your administrator.",
    ),
    (
        r"ANTHROPIC_API_KEY.*not found",
        "SERVICE_CONFIG_ERROR",
        "AI service is not properly configured. Please contact your administrator.",
    ),
    (
        r"authentication.*failed",
        "SERVICE_AUTH_ERROR",
        "Unable to authenticate with external service. Please contact your administrator.",
    ),
    # Rate limiting
    (
        r"rate.?limit",
        "RATE_LIMIT_ERROR",
        "Service temporarily unavailable due to high demand. Please try again in a few minutes.",
    ),
    (
        r"too many requests",
        "RATE_LIMIT_ERROR",
        "Service temporarily unavailable due to high demand. Please try again in a few minutes.",
    ),
    (r"quota.*exceeded", "QUOTA_ERROR", "Usage quota exceeded. Please contact your administrator."),
    # Network/Connection errors
    (r"connection.*refused", "CONNECTION_ERROR", "Unable to connect to external service. Please try again later."),
    (r"connection.*timeout", "CONNECTION_ERROR", "Connection timed out. Please try again later."),
    (
        r"network.*unreachable",
        "CONNECTION_ERROR",
        "Network error occurred. Please check your connection and try again.",
    ),
    (r"DNS.*resolution.*failed", "CONNECTION_ERROR", "Unable to reach external service. Please try again later."),
    # Claude Code specific errors
    (
        r"Command failed with exit code 1.*Invalid API key",
        "SERVICE_AUTH_ERROR",
        "Unable to connect to the AI service. Please contact your administrator.",
    ),
    (
        r"Command failed with exit code 1",
        "EXTERNAL_SERVICE_ERROR",
        "AI analysis service encountered an error. Please try again or contact support.",
    ),
    (
        r"Claude Code.*not available",
        "SERVICE_UNAVAILABLE",
        "AI analysis service is not available. Please contact your administrator.",
    ),
    (
        r"Node\.?js not found",
        "SERVICE_CONFIG_ERROR",
        "AI service dependencies are not properly configured. Please contact your administrator.",
    ),
    # Repository/Git errors
    (
        r"repository.*not found",
        "REPO_NOT_FOUND",
        "Repository not found or access denied. Please check the repository URL and permissions.",
    ),
    (r"clone.*failed", "REPO_ACCESS_ERROR", "Unable to access repository. Please check permissions and try again."),
    (
        r"authentication.*required.*repository",
        "REPO_AUTH_ERROR",
        "Repository requires authentication. Please connect your GitHub account.",
    ),
    # File/Upload errors
    (
        r"Failed to load scan file",
        "SCAN_FILE_ERROR",
        "Unable to process the uploaded scan file. Please check the file format and try again.",
    ),
    (
        r"No vulnerabilities found",
        "NO_VULNERABILITIES",
        "No vulnerabilities found in the scan file. Please upload a valid scan report.",
    ),
    (
        r"unsupported.*format",
        "UNSUPPORTED_FORMAT",
        "Unsupported file format. Please upload a SARIF, JSON, or CSV scan file.",
    ),
    # Timeout errors
    (
        r"timeout|timed.?out",
        "TIMEOUT_ERROR",
        "Operation timed out. Please try again with fewer vulnerabilities or contact support.",
    ),
    (
        r"exceeded.*time.*limit",
        "TIMEOUT_ERROR",
        "Operation exceeded time limit. Please try again with fewer vulnerabilities.",
    ),
    # Database errors (should not expose details)
    (
        r"database.*error|db.*error|sqlalchemy",
        "INTERNAL_ERROR",
        "An internal error occurred. Please try again or contact support.",
    ),
    (
        r"integrity.*error|duplicate.*key",
        "INTERNAL_ERROR",
        "An internal error occurred. Please try again or contact support.",
    ),
    # Generic external service errors
    (r"external.*service.*error", "EXTERNAL_SERVICE_ERROR", "External service error. Please try again later."),
]


def get_user_friendly_error(error: Exception) -> Tuple[str, str]:
    """
    Convert a technical error into a user-friendly message.

    Args:
        error: The exception that occurred

    Returns:
        Tuple of (error_code, user_friendly_message)
    """
    error_str = str(error).lower()

    for pattern, error_code, user_message in ERROR_PATTERNS:
        if re.search(pattern, error_str, re.IGNORECASE):
            # Log the actual error for debugging
            logger.error(f"Error mapped to {error_code}: {error}")
            return error_code, user_message

    # Default fallback - don't expose raw error
    logger.error(f"Unmapped error: {error}")
    return "UNKNOWN_ERROR", "An unexpected error occurred. Please try again or contact support."


def sanitize_error_message(error_msg: str) -> str:
    """
    Sanitize an error message to remove sensitive information.

    Args:
        error_msg: Raw error message

    Returns:
        Sanitized error message safe for user display
    """
    # Patterns to redact
    redact_patterns = [
        # API keys
        (r"sk-ant-[a-zA-Z0-9\-_]+", "[REDACTED_API_KEY]"),
        (r"sk-[a-zA-Z0-9\-_]{20,}", "[REDACTED_API_KEY]"),
        (r"api[_-]?key[=:]\s*['\"]?[a-zA-Z0-9\-_]+['\"]?", "api_key=[REDACTED]"),
        # File paths (internal)
        (r"/app/[^\s]+", "[INTERNAL_PATH]"),
        (r"/tmp/[^\s]+", "[TEMP_PATH]"),  # nosec B108
        (r"/usr/local/[^\s]+", "[SYSTEM_PATH]"),
        # IP addresses
        (r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", "[IP_ADDRESS]"),
        # Tokens
        (r"token[=:]\s*['\"]?[a-zA-Z0-9\-_\.]+['\"]?", "token=[REDACTED]"),
        (r"bearer\s+[a-zA-Z0-9\-_\.]+", "Bearer [REDACTED]"),
        # Database connection strings
        (r"postgresql://[^\s]+", "[DATABASE_URL]"),
        (r"mysql://[^\s]+", "[DATABASE_URL]"),
        (r"redis://[^\s]+", "[REDIS_URL]"),
        # Stack traces (simplify)
        (r"Traceback \(most recent call last\):.*", "[STACK_TRACE_REDACTED]"),
        (r"File \"[^\"]+\", line \d+", "[FILE_REFERENCE]"),
    ]

    sanitized = error_msg
    for pattern, replacement in redact_patterns:
        sanitized = re.sub(pattern, replacement, sanitized, flags=re.IGNORECASE | re.DOTALL)

    return sanitized


def format_error_for_job(error: Exception) -> dict:
    """
    Format an error for job status/result storage.

    Args:
        error: The exception that occurred

    Returns:
        Dictionary with error details suitable for job storage
    """
    error_code, user_message = get_user_friendly_error(error)

    return {
        "error_code": error_code,
        "message": user_message,
        "technical_details": sanitize_error_message(str(error)),
    }


# Specific error classes for better handling
class TriageError(Exception):
    """Base class for triage-related errors."""

    def __init__(self, message: str, error_code: str = "TRIAGE_ERROR", user_message: str = None):
        super().__init__(message)
        self.error_code = error_code
        self.user_message = user_message or "Triage operation failed. Please try again."


class ServiceConfigurationError(TriageError):
    """Raised when a service is not properly configured."""

    def __init__(self, message: str):
        super().__init__(
            message,
            error_code="SERVICE_CONFIG_ERROR",
            user_message="Service is not properly configured. Please contact your administrator.",
        )


class ServiceAuthenticationError(TriageError):
    """Raised when authentication with an external service fails."""

    def __init__(self, message: str):
        super().__init__(
            message,
            error_code="SERVICE_AUTH_ERROR",
            user_message="Unable to authenticate with external service. Please contact your administrator.",
        )


class ExternalServiceError(TriageError):
    """Raised when an external service fails."""

    def __init__(self, message: str):
        super().__init__(
            message,
            error_code="EXTERNAL_SERVICE_ERROR",
            user_message="External service encountered an error. Please try again later.",
        )
