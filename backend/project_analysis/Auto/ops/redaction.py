"""Extended secret redaction for AutoFix operations.

Builds on T3's ``github.redaction.redact_token`` with additional patterns
for DB URLs, API keys, private keys, webhook secrets, and generic secrets.
"""

from __future__ import annotations

import re
from typing import Any

from project_analysis.Auto.github.redaction import redact_token

_REDACTED = "***REDACTED***"

_EXTRA_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # DB connection strings with embedded passwords
    (re.compile(r"(://[^:/?#]+:)[^@/?#]+(@)", re.IGNORECASE), rf"\g<1>{_REDACTED}\2"),
    # Generic API key patterns (key=..., api_key=..., apikey=...)
    (re.compile(r"(?i)(api[_-]?key\s*[:=]\s*)[\"']?[A-Za-z0-9_\-]{8,}[\"']?"), rf"\1{_REDACTED}"),
    # AWS-style secret keys
    (re.compile(r"(?i)(aws[_-]?secret[_-]?access[_-]?key\s*[:=]\s*)\S+"), rf"\1{_REDACTED}"),
    # Private key blocks
    (
        re.compile(r"-----BEGIN\s+(?:RSA\s+)?PRIVATE\s+KEY-----[\s\S]*?-----END\s+(?:RSA\s+)?PRIVATE\s+KEY-----"),
        _REDACTED,
    ),
    # Webhook secrets / signing keys
    (re.compile(r"(?i)(webhook[_-]?secret\s*[:=]\s*)[\"']?\S+[\"']?"), rf"\1{_REDACTED}"),
    # Generic secret / password env-style patterns
    (
        re.compile(
            r"(?i)((?:secret|password|passwd|token|credentials?)[_-]?\w*\s*[:=]\s*)[\"']?[^\s\"',;}{]{4,}[\"']?"
        ),
        rf"\1{_REDACTED}",
    ),
    # Basic auth in URLs (user:pass@host)
    (re.compile(r"(https?://[^:/?#]+:)[^@/?#]+(@[^/?#]+)", re.IGNORECASE), rf"\1{_REDACTED}\2"),
]


def redact_secrets(value: str) -> str:
    """Redact all known secret patterns from a string.

    Applies T3's GitHub token redaction, then extends with DB URLs,
    API keys, private keys, and other common secret patterns.
    """
    result = redact_token(value)
    for pattern, replacement in _EXTRA_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def redact_mapping(mapping: dict[str, Any]) -> dict[str, Any]:
    """Deep-redact all string values in a dict (recursively).

    Returns a new dict; the original is not mutated.
    """
    out: dict[str, Any] = {}
    for k, v in mapping.items():
        if isinstance(v, str):
            out[k] = redact_secrets(v)
        elif isinstance(v, dict):
            out[k] = redact_mapping(v)
        elif isinstance(v, (list, tuple)):
            out[k] = _redact_sequence(v)
        else:
            out[k] = v
    return out


def _redact_sequence(seq: list | tuple) -> list:
    """Redact string values within a list/tuple (returns a list)."""
    result = []
    for item in seq:
        if isinstance(item, str):
            result.append(redact_secrets(item))
        elif isinstance(item, dict):
            result.append(redact_mapping(item))
        elif isinstance(item, (list, tuple)):
            result.append(_redact_sequence(item))
        else:
            result.append(item)
    return result


def safe_error_message(exc: BaseException) -> str:
    """Extract the message from an exception and redact any secrets."""
    try:
        raw = f"{type(exc).__name__}: {exc}"
    except Exception:
        raw = "UnknownError"
    return redact_secrets(raw[:2000])
