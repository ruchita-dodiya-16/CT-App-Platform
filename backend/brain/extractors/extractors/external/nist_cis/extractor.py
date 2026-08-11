"""NIST CSF + CIS Controls — high-level frame catalog."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)

_NIST_CSF_CORE = [
    ("ID.AM", "Asset Management"),
    ("ID.GV", "Governance"),
    ("PR.AC", "Identity Management & Access Control"),
    ("PR.DS", "Data Security"),
    ("DE.AE", "Anomalies & Events"),
    ("DE.CM", "Continuous Monitoring"),
    ("RS.AN", "Analysis"),
    ("RS.MI", "Mitigation"),
    ("RC.RP", "Recovery Planning"),
]
_CIS_V8_TOP = [
    ("CIS.1", "Inventory and Control of Enterprise Assets"),
    ("CIS.2", "Inventory and Control of Software Assets"),
    ("CIS.3", "Data Protection"),
    ("CIS.4", "Secure Configuration"),
    ("CIS.5", "Account Management"),
    ("CIS.6", "Access Control Management"),
    ("CIS.7", "Continuous Vulnerability Management"),
    ("CIS.8", "Audit Log Management"),
]


class NISTCISExtractor(ExternalFeedExtractor):
    name = "nist_cis"
    feed_atom_type = "compliance_framework"

    async def fetch(self) -> Any:
        return {"nist": _NIST_CSF_CORE, "cis": _CIS_V8_TOP}

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        if not isinstance(payload, dict):
            return records
        for code, title in payload.get("nist") or []:
            records.append(
                base_external_atom(
                    atom_id=f"nist_{code.replace('.', '_')}",
                    atom_type="compliance_framework",
                    source="nist_csf",
                    confidence=1.0,
                    evidence=title,
                    payload={
                        "feed": "nist_csf",
                        "feed_id": code,
                        "framework": "nist_csf",
                        "title": f"NIST CSF {code}: {title}",
                        "summary": title,
                    },
                )
            )
        for code, title in payload.get("cis") or []:
            records.append(
                base_external_atom(
                    atom_id=f"cis_{code.replace('.', '_')}",
                    atom_type="compliance_framework",
                    source="cis_v8",
                    confidence=1.0,
                    evidence=title,
                    payload={
                        "feed": "cis_v8",
                        "feed_id": code,
                        "framework": "cis_v8",
                        "title": f"CIS Control {code}: {title}",
                        "summary": title,
                    },
                )
            )
        return records
