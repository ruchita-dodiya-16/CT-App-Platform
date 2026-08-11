"""GHSA — GitHub Security Advisories REST endpoint."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from extractors._framework.config import get_settings
from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)


class GHSAExtractor(ExternalFeedExtractor):
    name = "ghsa"
    feed_atom_type = "external_intel"
    feed_url = "https://api.github.com/advisories?per_page=100"

    def __init__(self) -> None:
        super().__init__()
        s = get_settings()
        token = s.GHSA_TOKEN or s.GITHUB_API_TOKEN
        if token:
            self.feed_headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            }

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        if not isinstance(payload, list):
            return []
        records: list[dict[str, Any]] = []
        for adv in payload:
            ghsa_id = adv.get("ghsa_id")
            if not ghsa_id:
                continue
            records.append(
                base_external_atom(
                    atom_id=f"ghsa_{ghsa_id}",
                    atom_type="external_intel",
                    source="ghsa",
                    confidence=0.95,
                    evidence=(adv.get("summary") or "")[:512],
                    payload={
                        "feed": "ghsa",
                        "feed_id": ghsa_id,
                        "title": adv.get("summary") or ghsa_id,
                        "summary": adv.get("description"),
                        "severity": (adv.get("severity") or "medium").lower(),
                        "cve_id": adv.get("cve_id"),
                        "cvss_score": (adv.get("cvss") or {}).get("score"),
                        "cwe_ids": [c.get("cwe_id") for c in (adv.get("cwes") or [])],
                        "published": adv.get("published_at"),
                        "modified": adv.get("updated_at"),
                        "references": adv.get("references") or [],
                    },
                )
            )
        return records
