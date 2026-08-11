"""NVD CVE extractor — uses NVD 2.0 API."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from extractors._framework.config import get_settings
from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)


class NVDExtractor(ExternalFeedExtractor):
    name = "nvd"
    feed_atom_type = "external_intel"

    def __init__(self) -> None:
        super().__init__()
        s = get_settings()
        # Last 4-hour window — generous overlap, idempotent on (org_id, id).
        end = datetime.now(UTC)
        start = end - timedelta(hours=4)
        # NVD 2.0 requires ISO 8601 without raw '+' (unencoded '+' becomes
        # a space in query-strings, causing 4xx).  Omitting the tz offset is
        # accepted by NVD and treated as UTC.
        _fmt = "%Y-%m-%dT%H:%M:%S.000"
        url = (
            "https://services.nvd.nist.gov/rest/json/cves/2.0"
            f"?lastModStartDate={start.strftime(_fmt)}"
            f"&lastModEndDate={end.strftime(_fmt)}"
            "&resultsPerPage=200"
        )
        self.feed_url = url
        if s.NVD_API_KEY:
            self.feed_headers = {"apiKey": s.NVD_API_KEY}

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for entry in (
            (payload.get("vulnerabilities") or []) if isinstance(payload, dict) else []
        ):
            cve = entry.get("cve") or {}
            cve_id = cve.get("id")
            if not cve_id:
                continue
            metrics = cve.get("metrics") or {}
            score = 0.0
            for k in ("cvssMetricV31", "cvssMetricV30", "cvssMetricV2"):
                arr = metrics.get(k)
                if arr:
                    score = float(arr[0].get("cvssData", {}).get("baseScore", 0) or 0)
                    break
            severity = (
                "critical"
                if score >= 9
                else "high"
                if score >= 7
                else "medium"
                if score >= 4
                else "low"
            )
            descr = ""
            for d in cve.get("descriptions") or []:
                if d.get("lang") == "en":
                    descr = d.get("value", "")
                    break
            records.append(
                base_external_atom(
                    atom_id=f"nvd_{cve_id}",
                    atom_type="external_intel",
                    source="nvd",
                    confidence=0.98,
                    evidence=descr[:512],
                    payload={
                        "feed": "nvd",
                        "feed_id": cve_id,
                        "title": cve_id,
                        "summary": descr,
                        "cvss_score": score,
                        "severity": severity,
                        "published": cve.get("published"),
                        "modified": cve.get("lastModified"),
                        "references": [
                            r.get("url") for r in (cve.get("references") or [])
                        ],
                        "cwe_ids": [
                            w.get("description", [{}])[0].get("value")
                            for w in (cve.get("weaknesses") or [])
                            if w.get("description")
                        ],
                    },
                )
            )
        return records
