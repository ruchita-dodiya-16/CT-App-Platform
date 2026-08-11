"""
Secret resolution and redaction helpers.

All secret access and content redaction lives here.
- Never log raw API keys, authorization headers, or PII.
- Env var references in YAML use ${VAR_NAME} syntax.
"""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any

_ENV_VAR_PATTERN = re.compile(r"\$\{([^}]+)\}")

# Patterns that indicate a value contains a secret and must be redacted.
_SECRET_FIELD_PATTERNS: tuple[str, ...] = (
    "api_key",
    "api_secret",
    "password",
    "token",
    "secret",
    "credential",
    "authorization",
    "bearer",
    "private_key",
)

# Truncation for redacted previews
_REDACT_PLACEHOLDER = "[REDACTED]"
_PREVIEW_MAX_CHARS = 300


def resolve_env_var(value: str) -> str:
    """Expand ${VAR_NAME} references in a string using environment variables.

    Raises ValueError if a referenced variable is not set.
    """

    def _expand(match: re.Match) -> str:
        var_name = match.group(1)
        env_val = os.environ.get(var_name)
        if env_val is None:
            raise ValueError(
                f"Environment variable '{var_name}' is referenced in config but not set."
            )
        return env_val

    return _ENV_VAR_PATTERN.sub(_expand, value)


def resolve_env_var_optional(value: str, default: str = "") -> str:
    """Like resolve_env_var but returns default instead of raising when var is missing."""

    def _expand(match: re.Match) -> str:
        var_name = match.group(1)
        return os.environ.get(var_name, default)

    return _ENV_VAR_PATTERN.sub(_expand, value)


def resolve_nested(obj: Any) -> Any:
    """Recursively resolve ${VAR} references in dicts/lists/strings."""
    if isinstance(obj, str):
        return resolve_env_var(obj)
    if isinstance(obj, dict):
        return {k: resolve_nested(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [resolve_nested(item) for item in obj]
    return obj


def is_secret_field(field_name: str) -> bool:
    """Return True if the field name suggests it holds a secret value."""
    lower = field_name.lower()
    return any(pattern in lower for pattern in _SECRET_FIELD_PATTERNS)


def redact_value(value: str, field_name: str = "") -> str:
    """Redact a value if the field name suggests it is sensitive."""
    if is_secret_field(field_name):
        return _REDACT_PLACEHOLDER
    return value


def redact_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a dict with sensitive values redacted."""
    out: dict[str, Any] = {}
    for k, v in data.items():
        if is_secret_field(k):
            out[k] = _REDACT_PLACEHOLDER
        elif isinstance(v, dict):
            out[k] = redact_dict(v)
        elif isinstance(v, str):
            out[k] = v
        else:
            out[k] = v
    return out


def hash_content(content: str) -> str:
    """Return a SHA-256 hex digest of content (for audit logs)."""
    return hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()


def safe_prompt_preview(
    content: str,
    *,
    max_chars: int = _PREVIEW_MAX_CHARS,
    capture_allowed: bool = False,
) -> str | None:
    """Return a safe truncated preview of prompt content for audit logs.

    Returns None if capture is not allowed (default production behaviour).
    """
    if not capture_allowed:
        return None
    if not content:
        return ""
    preview = content[:max_chars]
    if len(content) > max_chars:
        preview += "...[truncated]"
    return preview


def redact_error_message(message: str) -> str:
    """Strip potential secrets from error messages before logging."""
    # Replace anything that looks like an API key (long hex/base64 strings)
    cleaned = re.sub(r"[A-Za-z0-9+/]{40,}", "[REDACTED_KEY]", message)
    # Replace bearer tokens
    cleaned = re.sub(r"[Bb]earer\s+\S+", "Bearer [REDACTED]", cleaned)
    return cleaned


def get_env_secret(var_name: str, *, required: bool = True) -> str | None:
    """Retrieve a secret from environment.

    Args:
        var_name: Environment variable name.
        required: If True, raises MissingSecretError when not set.

    Returns the value or None when not required and not set.
    """
    from ai_runtime.errors import MissingSecretError

    value = os.environ.get(var_name)
    if value is None and required:
        raise MissingSecretError(
            f"Required secret '{var_name}' is not set in environment."
        )
    return value
