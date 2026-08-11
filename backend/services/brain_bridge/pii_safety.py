"""Last-mile PII / secret redactor for the Platform-side ``/v1/brain/ask`` route.

Brain itself runs a Presidio-backed redactor (``brain_api.governance.pii``)
on every atom payload as it materialises. This module is a small
in-Platform safety net so that even if Brain regresses we never echo
high-confidence secret patterns back over the API surface.

We deliberately copy only the regex layer from
``brain_api.governance.pii._CUSTOM_RULES`` — adding Presidio at the
Platform tier would balloon the image with spaCy + en_core_web_sm.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

# Mirrors backend/brain/api/brain_api/governance/pii.py::_CUSTOM_RULES.
_CUSTOM_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BEARER", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}\b")),
    ("AWS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GH_TOKEN", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("OPENAI_KEY", re.compile(r"\bsk-[A-Za-z0-9-_]{20,}\b")),
    ("PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]+PRIVATE KEY-----")),
)


def redact_text(text: str) -> tuple[str, int]:
    """Redact secret-shaped substrings; return (redacted, hits)."""
    if not text:
        return text, 0
    hits = 0
    out = text
    for tag, pattern in _CUSTOM_RULES:
        new_out, n = pattern.subn(f"<{tag}_REDACTED>", out)
        if n:
            out = new_out
            hits += n
    return out, hits


def redact_payload(payload: Any) -> tuple[Any, int]:
    """Recursively walk dicts / lists / strings; redact in-place clones."""
    if isinstance(payload, str):
        return redact_text(payload)
    if isinstance(payload, Mapping):
        out: dict[str, Any] = {}
        total = 0
        for k, v in payload.items():
            rv, n = redact_payload(v)
            out[k] = rv
            total += n
        return out, total
    if isinstance(payload, list):
        results = [redact_payload(v) for v in payload]
        return [r[0] for r in results], sum(r[1] for r in results)
    return payload, 0
