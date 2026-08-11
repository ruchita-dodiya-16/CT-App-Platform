"""threat_linker — DETECTED_IN edges from ThreatAtom → CodeAtom/ServiceAtom."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from linkers._base import RealTimeLinker
from linkers.metrics import LINKER_EDGES
from linkers.neo4j_client import neo


def _safe_event_time(val: Any) -> str:
    s = str(val).strip() if val is not None else ""
    if not s or s == "None":
        return datetime.now(UTC).isoformat()
    if isinstance(val, (int, float)) or s.isdigit():
        try:
            return datetime.fromtimestamp(float(s) / 1000.0, tz=UTC).isoformat()
        except (OverflowError, ValueError):
            return datetime.now(UTC).isoformat()
    return s


class ThreatLinker(RealTimeLinker):
    name = "threat_linker"
    consume_topics = ("atoms.threat",)

    async def link(self, atom: Mapping[str, Any]) -> None:
        org_id = int(atom.get("org_id") or 0)
        if org_id <= 0:
            return
        payload = atom.get("payload") or {}
        repo = payload.get("affected_repo") or payload.get("repo")
        path = payload.get("affected_path") or payload.get("path")
        if not (repo and path):
            return
        file_id = f"code_{org_id}_{repo.replace('/', '_')}_{path.replace('/', '_')}"
        n = await neo.write(
            """
            MATCH (t:Atom {id: $tid, org_id: $org_id})
            MATCH (c:Atom {id: $cid, org_id: $org_id})
            MERGE (t)-[r:DETECTED_IN {org_id: $org_id}]->(c)
            ON CREATE SET r.source_system = $src,
                          r.confidence = $conf,
                          r.detection_method = $dm,
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "tid": atom["id"],
                "cid": file_id,
                "org_id": org_id,
                "src": atom.get("source_system", "threat_linker"),
                "conf": float(atom.get("confidence", 0.7)),
                "dm": atom.get("detection_method", "deterministic"),
                "event_time": _safe_event_time(atom.get("event_time")),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "DETECTED_IN").inc(n)

        # Map to CWE / MITRE if the payload supplies an id.
        cwe = payload.get("cwe_id")
        if cwe:
            cwe_id = f"cwe_{str(cwe).replace('-', '_')}"
            n2 = await neo.write(
                """
                MATCH (t:Atom {id: $tid, org_id: $org_id})
                MATCH (cwe:Atom {id: $cwe_id})
                MERGE (t)-[r:MAPS_TO {org_id: $org_id}]->(cwe)
                ON CREATE SET r.source_system = $src,
                              r.confidence = 1.0,
                              r.detection_method = 'deterministic',
                              r.event_time = datetime($event_time),
                              r.ingest_time = datetime()
                """,
                {
                    "tid": atom["id"],
                    "cwe_id": cwe_id,
                    "org_id": org_id,
                    "src": atom.get("source_system", "threat_linker"),
                    "event_time": _safe_event_time(atom.get("event_time")),
                },
            )
            if n2:
                LINKER_EDGES.labels(self.name, "MAPS_TO").inc(n2)
