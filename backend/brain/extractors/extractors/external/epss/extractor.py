"""EPSS — top-K daily."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from extractors._framework.config import get_settings
from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)


class EPSSExtractor(ExternalFeedExtractor):
    name = "epss"
    feed_atom_type = "exploitability"

    def __init__(self) -> None:
        super().__init__()
        s = get_settings()
        # Top-1000 by EPSS — covers the daily volatile set.
        self.feed_url = (
            f"{s.EPSS_BASE}?envelope=true&pretty=false&limit=1000&order=!epss"
        )

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        if not isinstance(payload, dict):
            return []
        records: list[dict[str, Any]] = []
        for row in payload.get("data") or []:
            cve = row.get("cve")
            if not cve:
                continue
            records.append(
                base_external_atom(
                    atom_id=f"epss_{cve}",
                    atom_type="exploitability",
                    source="epss",
                    confidence=0.9,
                    evidence=f"EPSS={row.get('epss')} percentile={row.get('percentile')}",
                    payload={
                        "feed": "epss",
                        "feed_id": cve,
                        "title": f"{cve} EPSS",
                        "cve_id": cve,
                        "epss_score": float(row.get("epss") or 0.0),
                        "epss_percentile": float(row.get("percentile") or 0.0),
                        "date": row.get("date"),
                    },
                )
            )
        return records
