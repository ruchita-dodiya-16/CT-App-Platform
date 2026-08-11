"""change_edge_linker — keeps ChangeAtom edges + denormalized roll-ups fresh.

Subscribes to every atom topic that may carry a `change_id`. On each event:

  1. Find / create the appropriate edge (HAS_INTENT, HAS_DECISION,
     HAS_PLAN_CHECK, HAS_REVIEW, INTRODUCES_RISK, RATED_BY, CAUSED_INCIDENT,
     PRODUCED_BY_AGENT, HAS_VERIFICATION, HAS_DISCUSSION).
  2. Refresh denormalized counts on `ChangeAtom.payload` + `last_event_at`.
  3. Recompute readiness via `readiness_scorer.compute_for_change`.

This linker is the heart of ADR-013's "Change is the spine".
"""

from __future__ import annotations

import logging
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from linkers._base import RealTimeLinker
from linkers.metrics import LINKER_EDGES
from linkers.neo4j_client import neo
from linkers.readiness_scorer import compute_for_change

log = logging.getLogger(__name__)

_EDGE_BY_TYPE: dict[str, str] = {
    "intent": "HAS_INTENT",
    "decision": "HAS_DECISION",
    "governance_trace": "HAS_PLAN_CHECK",
    "review": "HAS_REVIEW",
    "threat": "INTRODUCES_RISK",
    "external_intel": "INTRODUCES_RISK",
    "feedback": "RATED_BY",
    "incident": "CAUSED_INCIDENT",
    "agent": "PRODUCED_BY_AGENT",
    "verification": "HAS_VERIFICATION",
    "discussion": "HAS_DISCUSSION",
    "code": "INCLUDES_CODE",
    "dependency": "INCLUDES_DEPENDENCY",
    "merge": "HAS_REVIEW",
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _safe_event_time(val: Any) -> str:
    """Return a valid ISO-8601 string; fall back to now() if the atom lacks one."""
    s = str(val).strip() if val is not None else ""
    if not s or s == "None":
        return _now_iso()
    return s


def _payload(atom: Mapping[str, Any]) -> dict[str, Any]:
    raw = atom.get("payload") or {}
    if isinstance(raw, str):
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return dict(raw) if isinstance(raw, Mapping) else {}


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(v for v in values if v))


class ChangeEdgeLinker(RealTimeLinker):
    name = "change_edge_linker"
    consume_topics = (
        "atoms.intent",
        "atoms.decision",
        "atoms.governance_trace",
        "atoms.review",
        "atoms.threat",
        "atoms.external_intel",
        "atoms.feedback",
        "atoms.incident",
        "atoms.agent",
        "atoms.verification",
        "atoms.discussion",
        "atoms.code",
        "atoms.dependency",
        "atoms.merge",
    )

    async def link(self, atom: Mapping[str, Any]) -> None:
        org_id = int(atom.get("org_id") or 0)
        atype = atom.get("type", "")
        if org_id <= 0:
            return
        edge = _EDGE_BY_TYPE.get(atype)
        if not edge:
            return

        change_ids = await self._resolve_change_ids(atom, org_id)
        if not change_ids:
            return

        n = 0
        for change_id in change_ids:
            n += await neo.write(
                f"""
                MATCH (c:Atom {{id: $cid, org_id: $org_id, type: 'change'}})
                MATCH (n:Atom {{id: $nid, org_id: $org_id}})
                MERGE (c)-[r:{edge} {{org_id: $org_id}}]->(n)
                ON CREATE SET r.source_system = $src,
                              r.confidence = $conf,
                              r.detection_method = $dm,
                              r.event_time = datetime($event_time),
                              r.ingest_time = datetime()
                """,
                {
                    "cid": change_id,
                    "nid": atom["id"],
                    "org_id": org_id,
                    "src": atom.get("source_system", "change_edge_linker"),
                    "conf": float(atom.get("change_id_confidence", 1.0)),
                    "dm": atom.get("detection_method", "deterministic"),
                    "event_time": _safe_event_time(atom.get("event_time")),
                },
            )
        if n:
            LINKER_EDGES.labels(self.name, edge).inc(n)

        if atype == "governance_trace":
            await self._link_cites_policy(atom, org_id)

        # Refresh denormalized counts and readiness in one Cypher round-trip.
        for change_id in change_ids:
            await self._refresh_change_counts(change_id=change_id, org_id=org_id)
            readiness = await compute_for_change(change_id=change_id, org_id=org_id)
            await neo.write(
                """
                MATCH (c:Atom {id: $cid, org_id: $org_id, type: 'change'})
                WITH c, apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
                SET c.payload = apoc.convert.toJson(apoc.map.merge(pl, {
                    readiness_score: $score,
                    readiness_band: $band,
                    readiness_components: {
                        plan_check_pass_rate: $pcp,
                        risk_score: $risk,
                        human_review_coverage: $hrc,
                        precedent_safety: $prec,
                        sample_sizes: $sizes
                    },
                    readiness_computed_at: $now,
                    last_event_at: $now
                })),
                    c.readiness_band = $band
                """,
                {
                    "cid": change_id,
                    "org_id": org_id,
                    "score": readiness.score,
                    "band": readiness.band,
                    "pcp": readiness.components.plan_check_pass_rate,
                    "risk": readiness.components.risk_score,
                    "hrc": readiness.components.human_review_coverage,
                    "prec": readiness.components.precedent_safety,
                    "sizes": readiness.components.sample_sizes,
                    "now": _now_iso(),
                },
            )

    async def _resolve_change_ids(
        self, atom: Mapping[str, Any], org_id: int
    ) -> list[str]:
        direct = str(atom.get("change_id") or "")
        payload = _payload(atom)
        ids = [direct]

        for key in ("related_change_ids", "precedent_change_ids", "context_atom_ids"):
            values = payload.get(key) or []
            if isinstance(values, list):
                ids.extend(str(v) for v in values if str(v).startswith("chg_"))

        for match in payload.get("reference_matches") or []:
            if isinstance(match, Mapping) and match.get("change_id"):
                ids.append(str(match["change_id"]))

        refs = payload.get("extracted_refs") or {}
        if isinstance(refs, Mapping):
            ids.extend(await self._resolve_pr_refs(org_id, refs))

        if atom.get("type") in {"decision", "review", "merge"}:
            ids.extend(await self._resolve_pr_payload(org_id, payload))

        return _dedupe(ids)

    async def _resolve_pr_refs(
        self, org_id: int, refs: Mapping[str, Any]
    ) -> list[str]:
        pr_refs = []
        for ref in refs.get("pr_urls") or []:
            if not isinstance(ref, Mapping) or not ref.get("repo") or not ref.get("pr_number"):
                continue
            try:
                pr_number = int(ref["pr_number"])
            except (TypeError, ValueError):
                continue
            pr_refs.append({"repo": ref["repo"], "pr_number": pr_number})
        if not pr_refs:
            return []
        rows = await neo.run(
            """
            UNWIND $refs AS ref
            MATCH (n:Atom)
            WHERE n.org_id = $org_id
              AND n.superseded_by IS NULL
              AND n.type IN ['change', 'decision', 'review', 'merge']
            WITH ref, n, apoc.convert.fromJsonMap(coalesce(n.payload, '{}')) AS pl
            WHERE (pl.repo = ref.repo OR pl.full_name = ref.repo)
              AND toInteger(pl.pr_number) = ref.pr_number
            OPTIONAL MATCH (parent:Atom {id: n.change_id, org_id: $org_id, type: 'change'})
            OPTIONAL MATCH (linked:Atom {org_id: $org_id, type: 'change'})-[:HAS_DECISION|HAS_REVIEW]->(n)
            WITH coalesce(CASE WHEN n.type = 'change' THEN n END, parent, linked) AS c
            WHERE c IS NOT NULL
            RETURN DISTINCT c.id AS change_id
            """,
            {"org_id": org_id, "refs": pr_refs},
        )
        return [str(r["change_id"]) for r in rows if r.get("change_id")]

    async def _resolve_pr_payload(
        self, org_id: int, payload: Mapping[str, Any]
    ) -> list[str]:
        repo = payload.get("repo") or payload.get("full_name")
        pr_number = payload.get("pr_number")
        if not repo or pr_number is None:
            return []
        rows = await neo.run(
            """
            MATCH (c:Atom {org_id: $org_id, type: 'change'})
            WHERE c.superseded_by IS NULL
            WITH c, apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
            WHERE (pl.repo = $repo OR pl.full_name = $repo)
              AND toInteger(pl.pr_number) = toInteger($pr_number)
            RETURN DISTINCT c.id AS change_id
            """,
            {"org_id": org_id, "repo": repo, "pr_number": pr_number},
        )
        return [str(r["change_id"]) for r in rows if r.get("change_id")]

    async def _link_cites_policy(
        self, atom: Mapping[str, Any], org_id: int
    ) -> None:
        """Create CITES_POLICY edge from GovernanceTraceAtom -> PolicyAtom."""
        payload = atom.get("payload") or {}
        policy_id = str(payload.get("policy_id", ""))
        if not policy_id:
            return
        n = await neo.write(
            """
            MATCH (gt:Atom {id: $gt_id, org_id: $org_id})
            MATCH (p:Atom {type: 'policy', org_id: $org_id})
            WHERE p.id = $policy_id
               OR p.id ENDS WITH $policy_id_suffix
            MERGE (gt)-[r:CITES_POLICY {org_id: $org_id}]->(p)
            ON CREATE SET r.source_system = 'change_edge_linker',
                          r.confidence = 1.0,
                          r.detection_method = 'deterministic',
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "gt_id": atom["id"],
                "org_id": org_id,
                "policy_id": policy_id,
                "policy_id_suffix": f"_{policy_id}",
                "event_time": _safe_event_time(atom.get("event_time")),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "CITES_POLICY").inc(n)

    async def _refresh_change_counts(self, *, change_id: str, org_id: int) -> None:
        await neo.write(
            """
            MATCH (c:Atom {id: $cid, org_id: $org_id, type: 'change'})
            OPTIONAL MATCH (c)-[:HAS_DECISION]->(d:Atom)
            WITH c, count(d) AS dec
            OPTIONAL MATCH (c)-[:INTRODUCES_RISK]->(r:Atom)
            WITH c, dec, count(r) AS risk_count,
                 sum(CASE WHEN coalesce(r.severity, apoc.convert.fromJsonMap(coalesce(r.payload, '{}')).severity) = 'critical' THEN 1 ELSE 0 END) AS crit
            OPTIONAL MATCH (c)-[:RATED_BY]->(f:Atom)
            WITH c, dec, risk_count, crit, count(f) AS fb
            OPTIONAL MATCH (c)-[:HAS_DECISION]->(:Atom)-[:PRODUCED_BY_AGENT]->(:Atom)
            WITH c, dec, risk_count, crit, fb, count(*) AS agent_actions
            OPTIONAL MATCH (c)-[:HAS_VERIFICATION]->(v:Atom)
            WITH c, dec, risk_count, crit, fb, agent_actions, count(v) AS verif,
                 apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
            SET c.payload = apoc.convert.toJson(apoc.map.merge(pl, {
                decision_count: dec,
                risk_count: risk_count,
                risk_count_critical: crit,
                feedback_count: fb,
                agent_action_count: agent_actions,
                verification_count: verif
            }))
            """,
            {"cid": change_id, "org_id": org_id},
        )
