"""CISA Known Exploited Vulnerabilities."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from extractors._framework.config import get_settings
from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)


class CISAKEVExtractor(ExternalFeedExtractor):
    name = "cisa_kev"
    feed_atom_type = "known_exploited"

    def __init__(self) -> None:
        super().__init__()
        self.feed_url = get_settings().CISA_KEV_URL

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        if not isinstance(payload, dict):
            return []
        records: list[dict[str, Any]] = []
        for row in payload.get("vulnerabilities") or []:
            cve = row.get("cveID")
            if not cve:
                continue
            records.append(
                base_external_atom(
                    atom_id=f"kev_{cve}",
                    atom_type="known_exploited",
                    source="cisa_kev",
                    confidence=1.0,
                    evidence=row.get("shortDescription"),
                    payload={
                        "feed": "cisa_kev",
                        "feed_id": cve,
                        "title": f"{cve} (CISA KEV)",
                        "cve_id": cve,
                        "vendor_project": row.get("vendorProject"),
                        "product": row.get("product"),
                        "vulnerability_name": row.get("vulnerabilityName"),
                        "date_added": row.get("dateAdded"),
                        "due_date": row.get("dueDate"),
                        "ransomware_use": row.get(
                            "knownRansomwareCampaignUse", "Unknown"
                        ),
                        "required_action": row.get("requiredAction"),
                    },
                )
            )
        return records
