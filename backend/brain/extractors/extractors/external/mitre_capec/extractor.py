"""MITRE CAPEC — STIX-shaped published index."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)


class MITRECAPECExtractor(ExternalFeedExtractor):
    name = "mitre_capec"
    feed_atom_type = "mitre_capec"
    feed_url = (
        "https://raw.githubusercontent.com/mitre/cti/master/capec/2.1/stix-capec.json"
    )

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not isinstance(payload, dict):
            return []
        out: list[dict[str, Any]] = []
        for obj in payload.get("objects") or []:
            if obj.get("type") != "attack-pattern":
                continue
            ext_id = next(
                (
                    r.get("external_id")
                    for r in obj.get("external_references") or []
                    if r.get("source_name") == "capec"
                ),
                None,
            )
            if not ext_id:
                continue
            out.append(
                base_external_atom(
                    atom_id=f"capec_{ext_id}",
                    atom_type="mitre_capec",
                    source="mitre_capec",
                    confidence=1.0,
                    evidence=(obj.get("description") or "")[:512],
                    payload={
                        "feed": "mitre_capec",
                        "feed_id": ext_id,
                        "capec_id": ext_id,
                        "title": obj.get("name"),
                        "summary": obj.get("description"),
                    },
                )
            )
        return out
