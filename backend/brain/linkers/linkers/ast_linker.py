"""ast_linker — CALLS / IMPORTS / DEFINES edges from AST extractor output."""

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


class ASTLinker(RealTimeLinker):
    name = "ast_linker"
    consume_topics = ("atoms.function", "atoms.import")

    async def link(self, atom: Mapping[str, Any]) -> None:
        atype = atom.get("type")
        org_id = int(atom.get("org_id") or 0)
        if org_id <= 0:
            return

        if atype == "function":
            payload = atom.get("payload") or {}
            file_id = (
                f"code_{org_id}_{(payload.get('repo') or '').replace('/', '_')}_"
                f"{(payload.get('path') or '').replace('/', '_')}"
            )
            n = await neo.write(
                """
                MATCH (fn:Atom {id: $fn_id, org_id: $org_id})
                MATCH (file:Atom {id: $file_id, org_id: $org_id})
                MERGE (file)-[r:DEFINES {org_id: $org_id}]->(fn)
                ON CREATE SET r.source_system = $src,
                              r.confidence = $conf,
                              r.detection_method = 'ast',
                              r.event_time = datetime($event_time),
                              r.ingest_time = datetime()
                """,
                {
                    "fn_id": atom["id"],
                    "file_id": file_id,
                    "org_id": org_id,
                    "src": atom.get("source_system", "ast_linker"),
                    "conf": float(atom.get("confidence", 0.95)),
                    "event_time": _safe_event_time(atom.get("event_time")),
                },
            )
            if n:
                LINKER_EDGES.labels(self.name, "DEFINES").inc(n)

        elif atype == "import":
            payload = atom.get("payload") or {}
            file_id = (
                f"code_{org_id}_{(payload.get('repo') or '').replace('/', '_')}_"
                f"{(payload.get('path') or '').replace('/', '_')}"
            )
            n = await neo.write(
                """
                MATCH (file:Atom {id: $file_id, org_id: $org_id})
                MERGE (file)-[r:IMPORTS {
                    org_id: $org_id,
                    module: $module,
                    symbol: coalesce($symbol, '*')
                }]->(file)
                ON CREATE SET r.source_system = $src,
                              r.confidence = $conf,
                              r.detection_method = 'ast',
                              r.event_time = datetime($event_time),
                              r.ingest_time = datetime()
                """,
                {
                    "file_id": file_id,
                    "org_id": org_id,
                    "module": payload.get("module"),
                    "symbol": payload.get("symbol"),
                    "src": atom.get("source_system", "ast_linker"),
                    "conf": float(atom.get("confidence", 0.95)),
                    "event_time": _safe_event_time(atom.get("event_time")),
                },
            )
            if n:
                LINKER_EDGES.labels(self.name, "IMPORTS").inc(n)
