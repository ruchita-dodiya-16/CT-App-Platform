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

import asyncio
import hashlib
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Literal

import asyncpg
import redis.asyncio as aioredis
from aiokafka import AIOKafkaProducer
from brain_core.atoms.readiness import ReadinessSnapshotAtom, ReadinessSnapshotPayload

from linkers._base import RealTimeLinker
from linkers._impact import compute_impact_weight
from linkers.config import get_settings
from linkers.metrics import (
    LINKER_EDGES,
    READINESS_CACHE_HIT_RATIO,
    READINESS_EMIT_FAILED_TOTAL,
    READINESS_RECOMPUTES_TOTAL,
)
from linkers.neo4j_client import neo
from linkers.readiness_scorer import DEFAULT_WEIGHTS, compute_for_change

log = logging.getLogger(__name__)
_settings = get_settings()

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

_RECOMPUTE_ATOM_TYPES: frozenset[str] = frozenset(
    {
        "governance_trace",  # plan_check + ci components
        "review",  # human_review component
        "merge",  # human_review component
        "threat",  # risk component
        "external_intel",  # risk component
        "verification",  # agent_track component
        "agent",  # agent_track component
        "code",  # blast_radius / service_crit
        "dependency",  # blast_radius / service_crit
        "decision",  # precedent (rollback kind)
        "incident",  # precedent / rollback
    }
)

_PG_POOL: asyncpg.Pool | None = None
_REDIS: aioredis.Redis | None = None
_PRODUCER: AIOKafkaProducer | None = None

_ALLOWED_CHANGE_STATUSES: frozenset[str] = frozenset(
    {"intent", "open", "merged", "closed", "rolled_back"}
)
_CHANGE_STATUS_ALIASES: dict[str, str] = {
    "reviewing": "open",
    "review": "open",
    "in_review": "open",
    "approved": "open",
    "implementing": "open",
    "planning": "intent",
    "queued": "intent",
    "deployed": "merged",
    "released": "merged",
    "release": "merged",
    "rolledback": "rolled_back",
    "rolled-back": "rolled_back",
    "rollback": "rolled_back",
}


# Phase 2D (plan §4.2 #3): gate atom types that should produce
# ``(:ChangeAtom)<-[:GATED_BY]-(:GateAtom)`` edges whenever they touch
# the same service/scope as a change. The readiness-gate endpoint reads
# these edges deterministically so the page can answer "what's blocking
# this change?" without a fan-out query.
_GATE_TYPES: frozenset[str] = frozenset({
    "time_window",
    "on_call",
    "capacity",
    "slo_budget",
    "commitment",
    "canary",
    "performance",
})


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _safe_event_time(val: Any) -> str:
    """Return a valid ISO-8601 string; fall back to now() if the atom lacks one."""
    s = str(val).strip() if val is not None else ""
    if not s or s == "None":
        return _now_iso()
    if isinstance(val, (int, float)) or s.isdigit():
        try:
            return datetime.fromtimestamp(float(s) / 1000.0, tz=UTC).isoformat()
        except (OverflowError, ValueError):
            return _now_iso()
    return s


def _normalize_change_status(value: Any) -> Literal["intent", "open", "merged", "closed", "rolled_back"]:
    status = str(value or "intent").strip().lower().replace(" ", "_")
    status = _CHANGE_STATUS_ALIASES.get(status, status)
    if status in _ALLOWED_CHANGE_STATUSES:
        return status  # type: ignore[return-value]
    return "intent"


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
        "atoms.readiness_snapshot.recompute_request",
        # Phase 2D gate topics (plan §4.2 #3). When any of these atoms is
        # produced and touches a service/scope that a ChangeAtom owns we
        # emit GATED_BY edges so the readiness-gate endpoint can read
        # the gate state without a fan-out query.
        "atoms.time_window",
        "atoms.on_call",
        "atoms.capacity",
        "atoms.slo_budget",
        "atoms.commitment",
        "atoms.canary",
        "atoms.performance",
    )

    async def link(self, atom: Mapping[str, Any]) -> None:
        org_id = int(atom.get("org_id") or 0)
        atype = atom.get("type", "")
        change_id = str(atom.get("change_id") or "")
        if not atype and atom.get("request_id") and change_id and org_id > 0:
            await self._recompute_readiness(
                change_id,
                org_id,
                triggering_atom_id=str(atom.get("request_id")),
                triggering_event_kind="admin_recompute",
                event_time=_parse_dt(atom.get("requested_at")) or datetime.now(UTC),
            )
            return
        if org_id <= 0:
            return
        # Gate atoms take a separate code path because they fan out via
        # *scope* (service/repo/cluster) rather than the change_id that
        # the rest of the linker is built around.
        if atype in _GATE_TYPES:
            await self._link_gate(atom, org_id)
            return
        edge = _EDGE_BY_TYPE.get(atype)
        if not edge:
            return

        # Feedback is emitted directly by the brain-api /feedback route (and the
        # learning feedback paths) straight onto the bus — it never passes
        # through an extractor's Neo4j writer, so its node does not exist yet.
        # Upsert it here before linking; otherwise the MATCH below finds nothing
        # and the human verdict is silently dropped (no node, no RATED_BY edge,
        # learning + calibration starved).
        if atype == "feedback":
            await self._upsert_feedback_node(atom, org_id)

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
        if atype == "decision":
            await self._link_rollback(atom, org_id)

        for linked_change_id in change_ids:
            await self._refresh_change_counts(change_id=linked_change_id, org_id=org_id)
            if atype in _RECOMPUTE_ATOM_TYPES:
                await self._recompute_readiness(
                    linked_change_id,
                    org_id,
                    triggering_atom_id=str(atom["id"]),
                    triggering_event_kind="atom_event",
                    event_time=_parse_dt(atom.get("event_time")) or datetime.now(UTC),
                )

    async def _recompute_readiness(
        self,
        change_id: str,
        org_id: int,
        *,
        triggering_atom_id: str,
        triggering_event_kind: Literal["atom_event", "scheduled", "preview", "admin_recompute"],
        event_time: datetime,
        weights_loader: Any | None = None,
        neo_client: Any | None = None,
        pg_client: Any | None = None,
        redis_client: Any | None = None,
        redpanda_producer: Any | None = None,
        now_fn: Any | None = None,
    ) -> ReadinessSnapshotAtom | None:
        debounce_seconds = (
            10
            if triggering_event_kind == "atom_event"
            else getattr(_settings, "BRAIN_READINESS_RECOMPUTE_DEBOUNCE_S", 30)
        )
        debounce_key = f"{_settings.REDIS_NAMESPACE}:readiness:debounce:{org_id}:{change_id}"
        client = redis_client or await _redis()
        already_scheduled = not bool(await client.set(debounce_key, "1", nx=True, ex=debounce_seconds))
        if already_scheduled:
            return None

        neo_db = neo_client or neo
        load_weights = weights_loader or _sync_default_weights_loader
        if asyncio.iscoroutinefunction(load_weights):
            resolved_weights, weights_version = await load_weights(org_id)
        else:
            resolved_weights, weights_version = load_weights(org_id)
        result = await compute_for_change(
            change_id,
            org_id,
            weights=resolved_weights,
            weights_version=weights_version,
            now_fn=now_fn,
            weights_loader=weights_loader,
            neo_client=neo_db,
        )
        snapshot_atom_id = _snapshot_atom_id(change_id, event_time, weights_version)
        computed_at = (now_fn or (lambda: datetime.now(UTC)))()
        prior = await self._fetch_prior_snapshot(neo_db, change_id, org_id)
        change_meta = await self._fetch_change_metadata(neo_db, change_id, org_id)

        snapshot_atom = self._build_snapshot_atom(
            result=result,
            change_id=change_id,
            org_id=org_id,
            event_time=event_time,
            computed_at=computed_at,
            snapshot_atom_id=snapshot_atom_id,
            triggering_atom_id=triggering_atom_id,
            triggering_event_kind=triggering_event_kind,
            prior=prior,
        )
        payload = snapshot_atom.payload

        await self._persist_change_rollup(
            change_id=change_id,
            org_id=org_id,
            result=result,
            snapshot_atom_id=snapshot_atom_id,
            computed_at=computed_at,
        )
        if prior:
            await neo.write(
                """
                MATCH (old:Atom {id: $old_id, org_id: $org_id})
                MATCH (c:Atom {id: $cid, org_id: $org_id, type: 'change'})
                MERGE (old)-[:SUPERSEDED_BY {org_id: $org_id}]->(c)
                SET old.superseded_by = $new_id
                """,
                {
                    "old_id": prior,
                    "new_id": snapshot_atom_id,
                    "org_id": org_id,
                    "cid": change_id,
                },
            )
        await self._emit_snapshot(
            snapshot_atom,
            redpanda_producer=redpanda_producer,
        )
        await self._persist_timeseries(
            snapshot_atom,
            change_meta=change_meta,
            pg_client=pg_client,
        )
        await self._write_cache(
            org_id,
            change_id,
            payload,
            change_meta=change_meta,
            redis_client=redis_client,
        )
        READINESS_RECOMPUTES_TOTAL.labels(triggering_event_kind, str(org_id)).inc()
        return snapshot_atom

    def _build_snapshot_atom(
        self,
        *,
        result: Any,
        change_id: str,
        org_id: int,
        event_time: datetime,
        computed_at: datetime,
        snapshot_atom_id: str,
        triggering_atom_id: str,
        triggering_event_kind: Literal["atom_event", "scheduled", "preview", "admin_recompute"],
        prior: str | None,
    ) -> ReadinessSnapshotAtom:
        payload = ReadinessSnapshotPayload(
            score=result.score,
            score_unit=result.score_unit,
            band=result.band,
            confidence=result.confidence,
            components=result.components.model_dump(exclude={"sample_sizes"}, mode="json"),
            weights=result.weights,
            weights_version=result.weights_version,
            sample_sizes=result.components.sample_sizes,
            freshness=result.freshness,
            presence=result.presence,
            missing_signals=result.missing_signals,
            reasons=result.reasons,
            contradictions=result.contradictions,
            precedents=[
                item
                for item in [
                    self._precedent_from_change_id(change_id_value) for change_id_value in result.precedent_change_ids
                ]
                if item is not None
            ],
            evidence_atom_ids=result.evidence_atom_ids,
            evidence_atom_ids_truncated=result.evidence_atom_ids_truncated,
            evidence_atom_count=result.evidence_atom_count,
            triggering_atom_id=triggering_atom_id,
            triggering_event_kind=triggering_event_kind,
            supersedes=prior,
            degraded=result.degraded,
            degraded_reason=(result.missing_signals[0] if result.missing_signals else None),
            narrative=None,
            compute_latency_ms=result.compute_latency_ms,
            computed_at=computed_at,
            snapshot_atom_id=snapshot_atom_id,
        )
        return ReadinessSnapshotAtom(
            id=snapshot_atom_id,
            org_id=org_id,
            change_id=change_id,
            change_id_confidence=1.0,
            schema_version="atom.v1",
            source_system="change_edge_linker",
            detection_method="deterministic",
            confidence=result.confidence,
            event_time=event_time,
            ingest_time=computed_at,
            valid_from=event_time,
            evidence=f"{result.score}/100 {result.band}",
            payload=payload,
        )

    async def _persist_change_rollup(
        self,
        *,
        change_id: str,
        org_id: int,
        result: Any,
        snapshot_atom_id: str,
        computed_at: datetime,
    ) -> None:
        await neo.write(
            """
            MATCH (c:Atom {id: $cid, org_id: $org_id, type: 'change'})
            WITH c, apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
            SET c.payload = apoc.convert.toJson(apoc.map.merge(pl, {
                readiness_score: $score,
                readiness_band: $band,
                readiness_components: $components,
                readiness_weights_version: $weights_version,
                readiness_confidence: $confidence,
                readiness_computed_at: $now,
                last_readiness_snapshot_id: $snapshot_atom_id,
                last_event_at: $now
            })),
                c.readiness_band = $band,
                c.readiness_score = $score
            """,
            {
                "cid": change_id,
                "org_id": org_id,
                "score": result.score,
                "band": result.band,
                "components": json.loads(
                    json.dumps(result.components.model_dump(exclude={"sample_sizes"}, mode="json"))
                ),
                "weights_version": result.weights_version,
                "confidence": result.confidence,
                "snapshot_atom_id": snapshot_atom_id,
                "now": computed_at.isoformat(),
            },
        )

    async def _resolve_change_ids(self, atom: Mapping[str, Any], org_id: int) -> list[str]:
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

    async def _resolve_pr_refs(self, org_id: int, refs: Mapping[str, Any]) -> list[str]:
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

    async def _resolve_pr_payload(self, org_id: int, payload: Mapping[str, Any]) -> list[str]:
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

    async def _link_gate(self, atom: Mapping[str, Any], org_id: int) -> None:
        """Emit ``(:Atom {type:'change'})<-[:GATED_BY]-(:GateAtom)`` edges.

        We look at the gate atom's ``payload.scope`` / ``payload.service`` /
        ``payload.repo`` / ``payload.environment`` and match every active
        ChangeAtom for the org whose payload mentions one of the same
        scope tokens. The match is intentionally permissive (substring on
        the payload's repo / service fields) so a single SLO budget for
        ``checkout`` gates every Change that touches a service tagged
        ``checkout``. False positives are bounded by the directed edge —
        the readiness page interprets a GATED_BY presence as "ask this
        gate's status", not as a hard block.
        """
        payload = _payload(atom)
        scope_tokens: list[str] = []
        for key in ("scope", "service", "repo", "environment", "cluster"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                scope_tokens.append(value)
            elif isinstance(value, list):
                scope_tokens.extend(str(v) for v in value if isinstance(v, str))
        scope_tokens = _dedupe(scope_tokens)
        if not scope_tokens:
            return

        gate_id = atom.get("id")
        if not gate_id:
            return

        # We use APOC's regex-free Cypher rather than UNWIND-with-CONTAINS
        # because the ChangeAtom payload is stored as a JSON string.
        n = await neo.write(
            """
            UNWIND $tokens AS token
            MATCH (c:Atom {org_id: $org_id, type: 'change'})
            WHERE c.superseded_by IS NULL
              AND (toLower(coalesce(c.payload, '')) CONTAINS toLower(token)
                   OR toLower(coalesce(c.summary, '')) CONTAINS toLower(token)
                   OR toLower(coalesce(c.title, '')) CONTAINS toLower(token))
            MATCH (g:Atom {id: $gate_id, org_id: $org_id})
            MERGE (c)<-[r:GATED_BY {org_id: $org_id}]-(g)
            ON CREATE SET r.source_system = 'change_edge_linker',
                          r.gate_type = $gate_type,
                          r.confidence = $conf,
                          r.detection_method = 'scope_match',
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "tokens": scope_tokens,
                "org_id": org_id,
                "gate_id": gate_id,
                "gate_type": str(atom.get("type") or ""),
                "conf": float(atom.get("confidence") or 0.9),
                "event_time": _safe_event_time(atom.get("event_time")),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "GATED_BY").inc(n)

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

    async def _link_rollback(self, atom: Mapping[str, Any], org_id: int) -> None:
        payload = atom.get("payload") or {}
        if payload.get("kind") != "rollback" or not payload.get("original_change_id"):
            return
        n = await neo.write(
            """
            MATCH (src:Atom {id: $src_id, org_id: $org_id, type: 'change'})
            MATCH (dst:Atom {id: $dst_id, org_id: $org_id, type: 'change'})
            MERGE (src)-[:ROLLBACK_OF {org_id: $org_id}]->(dst)
            """,
            {
                "src_id": atom.get("change_id"),
                "dst_id": payload.get("original_change_id"),
                "org_id": org_id,
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "ROLLBACK_OF").inc(n)

    async def _upsert_feedback_node(self, atom: Mapping[str, Any], org_id: int) -> None:
        """Persist the FeedbackAtom node so it can be linked + consumed.

        Mirrors the subset of properties the extractor Neo4j writer would set
        for a feedback atom. Idempotent on (id, org_id).
        """
        payload = _payload(atom)
        await neo.write(
            """
            MERGE (n:Atom:FeedbackAtom {id: $id, org_id: $org_id})
            ON CREATE SET
                n.atom_id = $atom_id,
                n.type = 'feedback',
                n.schema_version = $schema_version,
                n.source_system = $source_system,
                n.detection_method = $detection_method,
                n.confidence = $confidence,
                n.evidence = $evidence,
                n.change_id = $change_id,
                n.change_id_confidence = $change_id_confidence,
                n.verdict = $verdict,
                n.payload = $payload,
                n.event_time = datetime($event_time),
                n.ingest_time = datetime(),
                n.valid_from = datetime($event_time)
            ON MATCH SET
                n.verdict = $verdict,
                n.payload = $payload
            """,
            {
                "id": atom["id"],
                "atom_id": atom.get("atom_id") or atom["id"],
                "org_id": org_id,
                "schema_version": atom.get("schema_version", "atom.v1"),
                "source_system": atom.get("source_system", "feedback"),
                "detection_method": atom.get("detection_method", "human"),
                "confidence": float(atom.get("confidence", 1.0)),
                "evidence": atom.get("evidence"),
                "change_id": atom.get("change_id"),
                "change_id_confidence": float(atom.get("change_id_confidence", 0.0)),
                "verdict": payload.get("verdict"),
                "payload": json.dumps(payload, default=str),
                "event_time": _safe_event_time(atom.get("event_time")),
            },
        )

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

    async def _fetch_prior_snapshot(self, neo_client: Any, change_id: str, org_id: int) -> str | None:
        rows = await neo_client.run(
            """
            MATCH (c:Atom {id: $cid, org_id: $org_id, type: 'change'})
            WITH apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
            RETURN pl.last_readiness_snapshot_id AS snapshot_id
            """,
            {"cid": change_id, "org_id": org_id},
        )
        if not rows:
            return None
        value = rows[0].get("snapshot_id")
        return str(value) if value else None

    async def _fetch_change_metadata(self, neo_client: Any, change_id: str, org_id: int) -> dict[str, Any]:
        rows = await neo_client.run(
            """
            MATCH (c:Atom {id: $cid, org_id: $org_id, type: 'change'})
            WITH c, properties(c) AS cp, apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
            OPTIONAL MATCH (c)-[:HAS_DECISION]->(d:Atom)
            WITH c, cp, pl, collect(apoc.convert.fromJsonMap(coalesce(d.payload, '{}')).target_branch) AS decision_target_branches
            OPTIONAL MATCH (svc:Atom {type:'service', org_id: $org_id})
            WHERE svc.id IN coalesce(apoc.convert.fromJsonList(coalesce(c.affected_services_json, '[]')), [])
               OR svc.name IN coalesce(apoc.convert.fromJsonList(coalesce(c.affected_services_json, '[]')), [])
            RETURN
              pl.primary_owner AS author_id,
              apoc.convert.fromJsonList(coalesce(c.affected_services_json, '[]')) AS affected_services,
              coalesce(pl.target_branch, head([branch IN decision_target_branches WHERE branch IS NOT NULL]), 'main') AS target_branch,
              coalesce(pl.sprint_id, null) AS sprint_id,
              coalesce(pl.project_id, cp.project_id) AS project_id,
              coalesce(pl.repo_full_name, pl.repo, cp.repo_full_name, cp.repo) AS repo_full_name,
              toInteger(pl.pr_number) AS pr_number,
              pl.branch AS branch,
              pl.head_sha AS head_sha,
              coalesce(pl.change_status, pl.status, 'intent') AS change_status,
              head([svc IN collect(DISTINCT svc) WHERE svc IS NOT NULL | coalesce(apoc.convert.fromJsonMap(coalesce(svc.payload, '{}')).criticality, 'unknown')]) AS service_criticality,
              toInteger(coalesce(pl.blast_radius, pl.n_files_changed, 0)) AS blast_radius,
              toInteger(coalesce(pl.n_files_changed, 0)) AS files_changed,
              toInteger(coalesce(pl.loc_changed, 0)) AS loc_changed
            """,
            {"cid": change_id, "org_id": org_id},
        )
        return rows[0] if rows else {}

    async def _persist_timeseries(
        self,
        snapshot_atom: ReadinessSnapshotAtom,
        *,
        change_meta: dict[str, Any],
        pg_client: Any | None = None,
    ) -> None:
        pool = pg_client or await _pg_pool()
        payload = snapshot_atom.payload
        event_time = snapshot_atom.event_time
        computed_at = payload.computed_at
        target_branch = str(change_meta.get("target_branch") or "main")
        iso_week = event_time.isocalendar()
        release_window_id = f"{target_branch}-{iso_week.year}-W{iso_week.week:02d}"
        affected_services = change_meta.get("affected_services") or []
        service_id = str(affected_services[0]) if affected_services else None
        sprint_id = change_meta.get("sprint_id")
        agent_kind = "human"
        if payload.components.get("agent_track", 1.0) < 1.0:
            agent_kind = "ai"
        is_ai_generated = agent_kind != "human"
        change_status = _normalize_change_status(change_meta.get("change_status"))
        service_criticality = str(change_meta.get("service_criticality") or "unknown")
        files_changed = int(change_meta.get("files_changed") or 0)
        loc_changed = int(change_meta.get("loc_changed") or 0)
        is_policy_blocked = any(
            reason.code in {"policy_violation", "tier0_autonomous_block"} for reason in payload.reasons
        )
        evidence_values = [1.0 if present else 0.0 for present in payload.presence.values()]
        evidence_completeness = sum(evidence_values) / len(evidence_values) if evidence_values else 0.0
        impact_weight = compute_impact_weight(
            service_criticality=service_criticality,
            files_changed=files_changed,
            loc_changed=loc_changed,
            is_policy_blocked=is_policy_blocked,
        )
        # project_id is TEXT but arrives as int from Neo4j; asyncpg won't coerce.
        raw_project_id = change_meta.get("project_id")
        project_id_text = str(raw_project_id) if raw_project_id is not None else None
        raw_repo = change_meta.get("repo_full_name")
        repo_full_name_text = str(raw_repo) if raw_repo is not None else None
        raw_pr_number = change_meta.get("pr_number")
        try:
            pr_number_int = int(raw_pr_number) if raw_pr_number is not None else None
        except (TypeError, ValueError):
            pr_number_int = None
        async with pool.acquire() as conn:
            if payload.supersedes:
                await conn.execute(
                    """
                    UPDATE readiness_timeseries
                    SET valid_to = $1
                    WHERE snapshot_atom_id = $2 AND org_id = $3
                    """,
                    event_time,
                    payload.supersedes,
                    snapshot_atom.org_id,
                )
            await conn.execute(
                """
                INSERT INTO readiness_timeseries (
                    snapshot_atom_id, org_id, change_id, weights_version, score, score_unit,
                    band, confidence, components_json, weights_json, sample_sizes_json,
                    freshness_json, reasons_json, contradictions_json, precedents_json,
                    presence_json, missing_signals_json, evidence_atom_ids, triggering_atom_id,
                    triggering_event_kind, supersedes, degraded, degraded_reason, narrative,
                    compute_latency_ms, release_window_id, sprint_id, service_id, agent_kind,
                    is_ai_generated, event_time, ingest_time, valid_from, valid_to, computed_at,
                    project_id, repo_full_name, pr_number, change_status, merged_at,
                    service_criticality, blast_radius, impact_weight, is_policy_blocked,
                    evidence_completeness
                ) VALUES (
                    $1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb,$10::jsonb,$11::jsonb,$12::jsonb,$13::jsonb,
                    $14::jsonb,$15::jsonb,$16::jsonb,$17::jsonb,$18,$19,$20,$21,$22,$23,$24,$25,
                    $26,$27,$28,$29,$30,$31,$32,$33,$34,$35,$36,$37,$38,$39,$40,$41,$42,$43,$44,$45
                )
                ON CONFLICT (snapshot_atom_id, computed_at) DO NOTHING
                """,
                snapshot_atom.id,
                snapshot_atom.org_id,
                snapshot_atom.change_id,
                payload.weights_version,
                payload.score,
                payload.score_unit,
                payload.band,
                payload.confidence,
                json.dumps(payload.components, default=str),
                json.dumps(payload.weights, default=str),
                json.dumps(payload.sample_sizes, default=str),
                json.dumps(payload.freshness, default=str),
                payload.reasons.model_dump_json()
                if hasattr(payload.reasons, "model_dump_json")
                else json.dumps([item.model_dump(mode="json") for item in payload.reasons], default=str),
                json.dumps([item.model_dump(mode="json") for item in payload.contradictions], default=str),
                json.dumps([item.model_dump(mode="json") for item in payload.precedents], default=str),
                json.dumps(payload.presence, default=str),
                json.dumps(payload.missing_signals, default=str),
                list(payload.evidence_atom_ids),
                payload.triggering_atom_id,
                payload.triggering_event_kind,
                payload.supersedes,
                payload.degraded,
                payload.degraded_reason,
                None,
                payload.compute_latency_ms,
                release_window_id,
                sprint_id,
                service_id,
                agent_kind,
                is_ai_generated,
                event_time,
                snapshot_atom.ingest_time,
                snapshot_atom.valid_from,
                snapshot_atom.valid_to,
                computed_at,
                project_id_text,
                repo_full_name_text,
                pr_number_int,
                change_status,
                computed_at if change_status == "merged" else None,
                service_criticality,
                int(change_meta.get("blast_radius") or 0),
                impact_weight,
                is_policy_blocked,
                evidence_completeness,
            )

    async def _write_cache(
        self,
        org_id: int,
        change_id: str,
        payload: ReadinessSnapshotPayload,
        *,
        change_meta: dict[str, Any] | None = None,
        redis_client: Any | None = None,
    ) -> None:
        client = redis_client or await _redis()
        cache_key = f"readiness:{org_id}:{change_id}"
        meta = change_meta or {}
        service_criticality = str(meta.get("service_criticality") or "unknown")
        files_changed = int(meta.get("files_changed") or 0)
        loc_changed = int(meta.get("loc_changed") or 0)
        is_policy_blocked = any(
            reason.code in {"policy_violation", "tier0_autonomous_block"} for reason in payload.reasons
        )
        evidence_values = [1.0 if present else 0.0 for present in payload.presence.values()]
        evidence_completeness = sum(evidence_values) / len(evidence_values) if evidence_values else 0.0
        impact_weight = compute_impact_weight(
            service_criticality=service_criticality,
            files_changed=files_changed,
            loc_changed=loc_changed,
            is_policy_blocked=is_policy_blocked,
        )
        if payload.band == "blocked":
            gate_recommendation = "NOT_READY"
        elif payload.band == "warn" or payload.missing_signals or evidence_completeness < 1.0:
            gate_recommendation = "NEEDS_REVIEW"
        else:
            gate_recommendation = "READY"
        body = {
            "schema_version": "readiness.v2",
            "change_id": change_id,
            "org_id": org_id,
            "score": payload.score,
            "score_unit": payload.score_unit,
            "band": payload.band,
            "confidence": payload.confidence,
            "gate_recommendation": gate_recommendation,
            "weights_version": payload.weights_version,
            "components": payload.components,
            "weights": payload.weights,
            "sample_sizes": payload.sample_sizes,
            "freshness": payload.freshness,
            "presence": payload.presence,
            "missing_signals": payload.missing_signals,
            "reasons": [item.model_dump(mode="json") for item in payload.reasons],
            "contradictions": [item.model_dump(mode="json") for item in payload.contradictions],
            "precedents": [item.model_dump(mode="json") for item in payload.precedents],
            "narrative": None,
            "degraded": payload.degraded,
            "degraded_reason": payload.degraded_reason,
            "compute_latency_ms": payload.compute_latency_ms,
            "computed_at": payload.computed_at.isoformat(),
            "snapshot_atom_id": payload.snapshot_atom_id,
            "triggering_atom_id": payload.triggering_atom_id,
            "triggering_event_kind": payload.triggering_event_kind,
            "project_id": str(meta.get("project_id")) if meta.get("project_id") is not None else None,
            "repo_full_name": str(meta.get("repo_full_name")) if meta.get("repo_full_name") is not None else None,
            "pr_number": int(meta["pr_number"]) if meta.get("pr_number") is not None else None,
            "change_status": _normalize_change_status(meta.get("change_status")),
            "service_criticality": service_criticality,
            "impact_weight": impact_weight,
            "is_policy_blocked": is_policy_blocked,
            "evidence_completeness": evidence_completeness,
        }
        await client.set(
            f"{_settings.REDIS_NAMESPACE}:{cache_key}",
            json.dumps(body, default=str),
            ex=getattr(_settings, "BRAIN_READINESS_CACHE_TTL_S", 600),
        )
        READINESS_CACHE_HIT_RATIO.labels(str(org_id)).set(1.0)

    async def _emit_snapshot(
        self,
        snapshot_atom: ReadinessSnapshotAtom,
        *,
        redpanda_producer: Any | None = None,
    ) -> None:
        producer = redpanda_producer or await _producer()
        payload = snapshot_atom.model_dump(mode="json")
        try:
            if hasattr(producer, "emit"):
                await producer.emit(
                    topic="atoms.readiness_snapshot",
                    payload=payload,
                    key=str(snapshot_atom.org_id),
                )
            else:
                await producer.send_and_wait(
                    "atoms.readiness_snapshot",
                    value=payload,
                    key=str(snapshot_atom.org_id).encode("utf-8"),
                )
        except Exception:
            READINESS_EMIT_FAILED_TOTAL.labels("atoms.readiness_snapshot").inc()
            log.exception("linker.readiness.emit_failed")

    def _precedent_from_change_id(self, change_id: str) -> Any | None:
        if not change_id:
            return None
        return {
            "change_id": change_id,
            "similarity": 0.0,
            "outcome": "unknown",
        }


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
        except ValueError:
            return None
    return None


def _snapshot_atom_id(change_id: str, event_time: datetime, weights_version: str) -> str:
    digest = hashlib.sha256(f"{change_id}|{event_time.isoformat()}|{weights_version}".encode("utf-8")).hexdigest()
    return f"atm_readiness_{digest[:26]}"


async def _pg_pool() -> asyncpg.Pool:
    global _PG_POOL
    if _PG_POOL is None:
        _PG_POOL = await asyncpg.create_pool(
            _settings.postgres_brain_dsn,
            min_size=1,
            max_size=4,
        )
    return _PG_POOL


async def _redis() -> aioredis.Redis:
    global _REDIS
    if _REDIS is None:
        _REDIS = aioredis.from_url(
            _settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
        )
    return _REDIS


async def _producer() -> AIOKafkaProducer:
    global _PRODUCER
    if _PRODUCER is None:
        _PRODUCER = AIOKafkaProducer(
            bootstrap_servers=_settings.REDPANDA_BOOTSTRAP,
            value_serializer=lambda item: json.dumps(item, default=str).encode("utf-8"),
            key_serializer=lambda item: str(item).encode("utf-8") if item is not None else None,
            acks="all",
            enable_idempotence=True,
        )
        await _PRODUCER.start()
    return _PRODUCER


def _sync_default_weights_loader(org_id: int) -> tuple[dict[str, float], str]:
    _ = org_id
    return dict(DEFAULT_WEIGHTS), "prs_v2"
