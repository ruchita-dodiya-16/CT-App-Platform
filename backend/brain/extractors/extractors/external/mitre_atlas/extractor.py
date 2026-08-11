"""MITRE ATLAS — adversarial machine-learning matrix."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)


class MITREATLASExtractor(ExternalFeedExtractor):
    name = "mitre_atlas"
    feed_atom_type = "adversarial_ai"
    feed_url = (
        "https://raw.githubusercontent.com/mitre-atlas/atlas-data/main/dist/ATLAS.yaml"
    )

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        # The endpoint can serve YAML or JSON depending on mirror; map best-effort.
        if isinstance(payload, str):
            try:
                import yaml  # type: ignore[import-untyped]

                payload = yaml.safe_load(payload)
            except Exception:
                return []
        if not isinstance(payload, dict):
            return []
        out: list[dict[str, Any]] = []
        for tech in (
            payload.get("matrices", [{}])[0].get("techniques", [])
            if payload.get("matrices")
            else payload.get("techniques", [])
        ):
            tid = tech.get("id")
            if not tid:
                continue
            out.append(
                base_external_atom(
                    atom_id=f"atlas_{tid}",
                    atom_type="adversarial_ai",
                    source="mitre_atlas",
                    confidence=1.0,
                    evidence=(tech.get("description") or "")[:512],
                    payload={
                        "feed": "mitre_atlas",
                        "feed_id": tid,
                        "title": tech.get("name") or tid,
                        "summary": tech.get("description"),
                        "tactics": tech.get("tactics") or [],
                    },
                )
            )
        return out
