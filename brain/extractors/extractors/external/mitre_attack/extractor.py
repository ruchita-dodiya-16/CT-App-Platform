"""MITRE ATT&CK — STIX 2.1 bundle."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)


class MITREATTACKExtractor(ExternalFeedExtractor):
    name = "mitre_attack"
    feed_atom_type = "mitre_technique"
    feed_url = (
        "https://raw.githubusercontent.com/mitre/cti/master/"
        "enterprise-attack/enterprise-attack.json"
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
                    if r.get("source_name") == "mitre-attack"
                ),
                None,
            )
            if not ext_id:
                continue
            out.append(
                base_external_atom(
                    atom_id=f"attack_{ext_id}",
                    atom_type="mitre_technique",
                    source="mitre_attack",
                    confidence=1.0,
                    evidence=(obj.get("description") or "")[:512],
                    payload={
                        "feed": "mitre_attack",
                        "feed_id": ext_id,
                        "framework": "mitre_attack_enterprise",
                        "technique_id": ext_id,
                        "title": obj.get("name"),
                        "summary": obj.get("description"),
                        "tactics": [
                            kp.get("phase_name")
                            for kp in (obj.get("kill_chain_phases") or [])
                        ],
                        "platforms": obj.get("x_mitre_platforms") or [],
                        "is_subtechnique": bool(obj.get("x_mitre_is_subtechnique")),
                    },
                )
            )
        return out
