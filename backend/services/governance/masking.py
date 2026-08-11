"""Redact sensitive fields from hook payloads before policy evaluation."""

from __future__ import annotations

import re
from typing import Any, Dict

# Match a sensitive word as a whole segment within a snake_case key.
# Anchors on start/end of string or underscore boundaries so compound
# words like "input_tokens" are NOT redacted, while "api_token" and
# "auth_token" still are.
_SENSITIVE_PATTERN = re.compile(
    r"(?:^|_)"
    r"(password|token|secret|api_key|authorization|access_token)"
    r"(?:_|$)",
    re.IGNORECASE,
)


class PrivacyMasker:
    def mask_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(payload)
        for k in list(out.keys()):
            if _SENSITIVE_PATTERN.search(k.lower()):
                out[k] = "[REDACTED]"
        meta = out.get("metadata")
        if isinstance(meta, dict):
            out["metadata"] = self.mask_payload(meta)
        return out
