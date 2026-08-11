"""decision_linker — PR/Decision → Code (ADDRESSES); Verification → Policy/Risk.

For DecisionAtom (PR open/merge): ADDRESSES edges to each touched file.
Also draws ChangeAtom -[HAS_DECISION/HAS_REVIEW]-> via change_edge_linker.
For VerificationAtom: CITES_POLICY / CITES_RISK edges per VerifyReason.atom_id.
"""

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


class DecisionLinker(RealTimeLinker):
    name = "decision_linker"
    consume_topics = ("atoms.decision", "atoms.review", "atoms.verification")

    async def link(self, atom: Mapping[str, Any]) -> None:
        atype = atom.get("type")
        org_id = int(atom.get("org_id") or 0)
        if org_id <= 0:
            return
        if atype == "decision":
            await self._handle_decision(atom, org_id)
        elif atype == "verification":
            await self._handle_verification(atom, org_id)

    async def _handle_decision(self, atom: Mapping[str, Any], org_id: int) -> None:
        payload = atom.get("payload") or {}
        repo = payload.get("repo")
        files = payload.get("files") or []
        if not (repo and files):
            return
        rows = []
        for p in files:
            path = p.get("path") if isinstance(p, dict) else p
            if not isinstance(path, str):
                continue
            rows.append(
                {
                    "did": atom["id"],
                    "fid": f"code_{org_id}_{repo.replace('/', '_')}_{path.replace('/', '_')}",
                    "org_id": org_id,
                    "src": atom.get("source_system", "decision_linker"),
                    "conf": float(atom.get("confidence", 1.0)),
                    "event_time": _safe_event_time(atom.get("event_time")),
                }
            )
        if not rows:
            return
        n = await neo.write(
            """
            UNWIND $rows AS row
            MATCH (d:Atom {id: row.did, org_id: row.org_id})
            MATCH (c:Atom {id: row.fid, org_id: row.org_id})
            MERGE (d)-[r:ADDRESSES {org_id: row.org_id}]->(c)
            ON CREATE SET r.source_system = row.src,
                          r.confidence = row.conf,
                          r.detection_method = 'deterministic',
                          r.event_time = datetime(row.event_time),
                          r.ingest_time = datetime()
            """,
            {"rows": rows},
        )
        if n:
            LINKER_EDGES.labels(self.name, "ADDRESSES").inc(n)

    async def _handle_verification(self, atom: Mapping[str, Any], org_id: int) -> None:
        payload = atom.get("payload") or {}
        agent_id = payload.get("agent_id")
        if agent_id:
            n_agent = await neo.write(
                """
                MATCH (v:Atom {id: $vid, org_id: $org_id})
                MATCH (a:Atom {id: $aid, org_id: $org_id})
                MERGE (v)-[r:PRODUCED_BY_AGENT {org_id: $org_id}]->(a)
                ON CREATE SET r.source_system = $src,
                              r.confidence = 1.0,
                              r.detection_method = 'deterministic',
                              r.event_time = datetime($event_time),
                              r.ingest_time = datetime()
                """,
                {
                    "vid": atom["id"],
                    "aid": agent_id,
                    "org_id": org_id,
                    "src": atom.get("source_system", "decision_linker"),
                    "event_time": _safe_event_time(atom.get("event_time")),
                },
            )
            if n_agent:
                LINKER_EDGES.labels(self.name, "PRODUCED_BY_AGENT").inc(n_agent)

        for reason in payload.get("reasons") or []:
            cited = reason.get("atom_id")
            code = reason.get("code")
            if not cited or not code:
                continue
            edge = "CITES_POLICY" if code in ("policy_violation",) else "CITES_RISK"
            n = await neo.write(
                f"""
                MATCH (v:Atom {{id: $vid, org_id: $org_id}})
                MATCH (target:Atom {{id: $cited}})
                MERGE (v)-[r:{edge} {{org_id: $org_id}}]->(target)
                ON CREATE SET r.source_system = $src,
                              r.confidence = $conf,
                              r.detection_method = 'deterministic',
                              r.event_time = datetime($event_time),
                              r.ingest_time = datetime(),
                              r.severity = $sev,
                              r.evidence = $ev
                """,
                {
                    "vid": atom["id"],
                    "cited": cited,
                    "org_id": org_id,
                    "src": atom.get("source_system", "decision_linker"),
                    "conf": 0.9,
                    "event_time": _safe_event_time(atom.get("event_time")),
                    "sev": reason.get("severity", "low"),
                    "ev": (reason.get("evidence") or "")[:512],
                },
            )
            if n:
                LINKER_EDGES.labels(self.name, edge).inc(n)
