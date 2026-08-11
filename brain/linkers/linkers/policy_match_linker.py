"""policy_match_linker — APPLIES_TO from PolicyAtom to CodeAtom paths."""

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
    return s


class PolicyMatchLinker(RealTimeLinker):
    name = "policy_match_linker"
    consume_topics = ("atoms.policy", "atoms.code")

    async def link(self, atom: Mapping[str, object]) -> None:
        org_id = int(atom.get("org_id") or 0)
        if org_id <= 0:
            return
        payload = atom.get("payload") or {}
        atype = atom.get("type")

        if atype == "policy":
            scope_paths = payload.get("scope_paths") or []
            if not scope_paths:
                return
            n = await neo.write(
                """
                MATCH (p:Atom {id: $pid, org_id: $org_id})
                MATCH (c:Atom {type: 'code', org_id: $org_id})
                WHERE any(sp IN $scopes WHERE coalesce(c.path, '') STARTS WITH sp
                          OR coalesce(c.path, '') CONTAINS sp)
                MERGE (p)-[r:APPLIES_TO {org_id: $org_id}]->(c)
                ON CREATE SET r.source_system = 'policy_match_linker',
                              r.confidence = 1.0,
                              r.detection_method = 'deterministic',
                              r.event_time = datetime($event_time),
                              r.ingest_time = datetime()
                """,
                {
                    "pid": atom["id"],
                    "org_id": org_id,
                    "scopes": scope_paths,
                    "event_time": _safe_event_time(atom.get("event_time")),
                },
            )
            if n:
                LINKER_EDGES.labels(self.name, "APPLIES_TO").inc(n)

        elif atype == "code":
            path = payload.get("path", "")
            if not path:
                return
            # Inverse direction: any policy whose scope matches this new file.
            n = await neo.write(
                """
                MATCH (c:Atom {id: $cid, org_id: $org_id})
                MATCH (p:Atom {type: 'policy', org_id: $org_id})
                WHERE any(sp IN apoc.convert.fromJsonList(coalesce(p.scope_paths_json, '[]'))
                          WHERE $path STARTS WITH sp OR $path CONTAINS sp)
                MERGE (p)-[r:APPLIES_TO {org_id: $org_id}]->(c)
                ON CREATE SET r.source_system = 'policy_match_linker',
                              r.confidence = 1.0,
                              r.detection_method = 'deterministic',
                              r.event_time = datetime($event_time),
                              r.ingest_time = datetime()
                """,
                {
                    "cid": atom["id"],
                    "org_id": org_id,
                    "path": path,
                    "event_time": _safe_event_time(atom.get("event_time")),
                },
            )
            if n:
                LINKER_EDGES.labels(self.name, "APPLIES_TO").inc(n)
