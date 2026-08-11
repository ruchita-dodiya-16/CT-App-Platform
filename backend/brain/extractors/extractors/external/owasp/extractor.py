"""OWASP Top 10 mirror — published JSON."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)

_OWASP_TOP10_2021 = [
    ("A01:2021", "Broken Access Control", "high"),
    ("A02:2021", "Cryptographic Failures", "high"),
    ("A03:2021", "Injection", "high"),
    ("A04:2021", "Insecure Design", "high"),
    ("A05:2021", "Security Misconfiguration", "medium"),
    ("A06:2021", "Vulnerable and Outdated Components", "high"),
    ("A07:2021", "Identification and Authentication Failures", "high"),
    ("A08:2021", "Software and Data Integrity Failures", "high"),
    ("A09:2021", "Security Logging and Monitoring Failures", "medium"),
    ("A10:2021", "Server-Side Request Forgery", "medium"),
]


class OWASPExtractor(ExternalFeedExtractor):
    name = "owasp"
    feed_atom_type = "compliance_framework"

    async def fetch(self) -> Any:
        # Static reference data — no HTTP call needed; we treat the static list
        # as the canonical "feed". Cached upstream as a stable JSON.
        return {"version": "2021", "items": _OWASP_TOP10_2021}

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        if not isinstance(payload, dict):
            return []
        records: list[dict[str, Any]] = []
        for code, title, severity in payload.get("items") or []:
            records.append(
                base_external_atom(
                    atom_id=f"owasp_{code.replace(':', '_')}",
                    atom_type="compliance_framework",
                    source="owasp",
                    confidence=1.0,
                    evidence=title,
                    payload={
                        "feed": "owasp",
                        "feed_id": code,
                        "framework": "owasp_top10_2021",
                        "title": f"{code} {title}",
                        "summary": title,
                        "severity": severity,
                        "version": payload.get("version"),
                    },
                )
            )
        return records
