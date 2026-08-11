"""Credential redaction for safe logging and error messages."""

from __future__ import annotations

import re

_TOKEN_PATTERNS = [
    re.compile(r"(Bearer\s+)\S+", re.IGNORECASE),
    re.compile(r"(token\s+)\S+", re.IGNORECASE),
    re.compile(r"(Authorization:\s*(?:Bearer|Basic|token)\s+)\S+", re.IGNORECASE),
    re.compile(r"(ghs_)\w+"),
    re.compile(r"(ghp_)\w+"),
    re.compile(r"(github_pat_)\w+"),
]

_REDACTED = "***REDACTED***"


def redact_token(text: str) -> str:
    """Strip GitHub tokens and Authorization header values from *text*."""
    result = text
    for pat in _TOKEN_PATTERNS:
        result = pat.sub(lambda m: m.group(1) + _REDACTED if m.lastindex else _REDACTED, result)
    return result
