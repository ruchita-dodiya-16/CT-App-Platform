"""MITRE CWE — top entries via published JSON mirror."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)

_CWE_TOP_25_2024 = [
    ("CWE-787", "Out-of-bounds Write", "high"),
    ("CWE-79", "Cross-site Scripting", "high"),
    ("CWE-89", "SQL Injection", "high"),
    ("CWE-352", "Cross-Site Request Forgery", "high"),
    ("CWE-22", "Path Traversal", "high"),
    ("CWE-125", "Out-of-bounds Read", "high"),
    ("CWE-78", "OS Command Injection", "high"),
    ("CWE-416", "Use After Free", "high"),
    ("CWE-862", "Missing Authorization", "high"),
    ("CWE-434", "Unrestricted Upload of File with Dangerous Type", "high"),
    ("CWE-94", "Code Injection", "high"),
    ("CWE-20", "Improper Input Validation", "medium"),
    ("CWE-77", "Command Injection", "high"),
    ("CWE-287", "Improper Authentication", "high"),
    ("CWE-269", "Improper Privilege Management", "high"),
    ("CWE-502", "Deserialization of Untrusted Data", "high"),
    ("CWE-200", "Information Exposure", "medium"),
    ("CWE-863", "Incorrect Authorization", "high"),
    ("CWE-918", "SSRF", "high"),
    ("CWE-119", "Buffer Overflow", "high"),
    ("CWE-476", "NULL Pointer Dereference", "medium"),
    ("CWE-798", "Hardcoded Credentials", "high"),
    ("CWE-190", "Integer Overflow", "high"),
    ("CWE-400", "Resource Exhaustion", "medium"),
    ("CWE-306", "Missing Authentication for Critical Function", "high"),
]


class MITRECWEExtractor(ExternalFeedExtractor):
    name = "mitre_cwe"
    feed_atom_type = "cwe"

    async def fetch(self) -> Any:
        # Pinned snapshot of CWE Top 25; full XML import is a future PR.
        return {"version": "4.13", "top25_2024": _CWE_TOP_25_2024}

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not isinstance(payload, dict):
            return out
        for code, title, severity in payload.get("top25_2024") or []:
            out.append(
                base_external_atom(
                    atom_id=f"cwe_{code.replace('-', '_')}",
                    atom_type="cwe",
                    source="mitre_cwe",
                    confidence=1.0,
                    evidence=title,
                    payload={
                        "feed": "mitre_cwe",
                        "feed_id": code,
                        "cwe_id": code,
                        "title": f"{code}: {title}",
                        "summary": title,
                        "severity": severity,
                        "version": payload.get("version"),
                        "list": "top25_2024",
                    },
                )
            )
        return out
