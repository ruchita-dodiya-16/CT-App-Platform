"""Shared regex patterns and small heuristics for Python body scanning.

Ports ``ct-mcp-latest/src/graph/patterns.py`` unchanged; used by both the
regex-style helpers and the AST-based indexer so sink detection stays
consistent.
"""

from __future__ import annotations

import re

_RE_CONN_EXEC = re.compile(
    r"(?P<receiver>\w+)\s*\.\s*execute\s*\(\s*(?P<arg>f?[\"'])",
)
_RE_CONN_EXEC_FSTRING = re.compile(
    r"\.execute\s*\(\s*f[\"']",
)
_RE_REQUESTS_CALL = re.compile(
    r"requests\s*\.\s*(?P<verb>get|post|put|patch|delete|request)\s*\(",
)
_RE_LOGGER_CALL = re.compile(
    r"(?P<logger>\w+)\s*\.\s*(?P<level>debug|info|warning|error|exception|critical)"
    r"\s*\(\s*(?P<rest>[^)]*?)(?:\)|$)",
    re.DOTALL,
)
_RE_SANITIZER_CALL = re.compile(
    r"(?:^|[^A-Za-z0-9])(?P<name>_?(?:assert_safe_|validate_|sanitize_|verify_|is_safe_)\w+)\s*\(",
)
_RE_UNSAFE_HELPER_CALL = re.compile(
    r"\b(?P<name>\w+(?:_unsafe|_like_unsafe|_raw_sql))\s*\(",
)
_RE_AUTH_CALL = re.compile(
    r"\b(?P<name>(?:require_|check_|assert_|verify_)(?:auth|permission|owner|access))\w*"
    r"\s*\(",
)


_SENSITIVE_LOG_KEYWORDS = (
    "payload",
    "password",
    "token",
    "secret",
    "authorization",
    "credit",
    "ssn",
    "api_key",
)


def is_sensitive_log_arg(arg_text: str) -> bool:
    lowered = arg_text.lower()
    return any(keyword in lowered for keyword in _SENSITIVE_LOG_KEYWORDS)
