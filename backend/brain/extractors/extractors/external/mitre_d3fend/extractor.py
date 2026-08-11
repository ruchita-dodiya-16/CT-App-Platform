"""MITRE D3FEND — published JSON-LD ontology."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)


class MITRED3FENDExtractor(ExternalFeedExtractor):
    name = "mitre_d3fend"
    feed_atom_type = "defensive_technique"
    feed_url = "https://d3fend.mitre.org/ontologies/d3fend.json"

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not isinstance(payload, dict):
            return []
        out: list[dict[str, Any]] = []
        for node in payload.get("@graph") or []:
            tid = node.get("d3f:d3fend-id")
            if not tid:
                continue
            label = node.get("rdfs:label") or ""
            if isinstance(label, dict):
                label = label.get("@value", "")
            out.append(
                base_external_atom(
                    atom_id=f"d3fend_{tid}",
                    atom_type="defensive_technique",
                    source="mitre_d3fend",
                    confidence=1.0,
                    evidence=label,
                    payload={
                        "feed": "mitre_d3fend",
                        "feed_id": tid,
                        "title": label or tid,
                        "summary": label,
                        "technique_id": tid,
                    },
                )
            )
        return out
