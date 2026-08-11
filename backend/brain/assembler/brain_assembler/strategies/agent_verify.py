"""agent_verify — addendum §1.5 + provenance emission.

7-step verify pipeline:
  1. load parent ChangeAtom + IntentAtom
  2. asyncio.gather over the 5 deterministic checks
  3. aggregate weighted score; pick verdict band; build reasons
  4. if explain=true → gcr_loop -> narrative (enriched anomaly explainer)
  5. emit VerificationAtom to atoms.verification bus topic
  6. emit ProvenanceAtom to atoms.provenance bus topic
  7. return report with compliance_controls_satisfied
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from typing import Any

from aiokafka import AIOKafkaProducer
from ulid import ULID

from brain_assembler.clients import embedder, neo4j
from brain_assembler.config import get_settings
from brain_assembler.graph_util import decode_stored_payload
from brain_assembler.pipeline import fetch_change
from brain_assembler.quality.gcr_loop import gcr_loop
from brain_assembler.types import (
    AssembleRequest,
    ContextBundle,
    ContextItem,
    Provenance,
)

_log = logging.getLogger(__name__)


def _missing_input_bundle(
    *,
    req: AssembleRequest,
    missing: list[str],
    started_at: float,
) -> ContextBundle:
    """Return a degraded bundle for malformed representative context probes."""
    reason = f"agent_verify requires inputs: {', '.join(missing)}"
    item = ContextItem(
        atom_id="agent_verify_missing_inputs",
        type="input_validation",
        summary=reason,
        score=0.0,
        payload={"missing_inputs": missing},
    )
    return ContextBundle(
        org_id=req.org_id,
        strategy="agent_verify",
        items=[item],
        provenance=[],
        extras={
            "error": "missing_required_inputs",
            "missing_inputs": missing,
            "message": reason,
        },
        latency_ms=int((time.perf_counter() - started_at) * 1000),
        cache_hit=False,
        degraded=True,
        cite_atom_ids=[],
    )


async def _policy_match(*, org_id: int, files: list[str]) -> list[dict[str, Any]]:
    if not files:
        return []
    client = await neo4j()
    rows = await client.read(
        """
        MATCH (p:PolicyAtom)
        WHERE p.org_id = $org_id
          AND p.superseded_by IS NULL
        RETURN DISTINCT p {.id, .source_system, .confidence,
                            .event_time, .summary,
                            .payload} AS pol
        """,
        {"org_id": org_id},
    )
    out = []
    for r in rows:
        p = r["pol"]
        if not p:
            continue
        p = decode_stored_payload(p)
        payload = p.get("payload") or {}
        rules = payload.get("rules") or []
        patterns = [rule.get("pattern") for rule in rules if rule.get("pattern")]
        if patterns and not any(
            _pattern_matches_file(pattern, path) for pattern in patterns for path in files
        ):
            continue
        enforcement = payload.get("enforcement", "warn")
        out.append(
            {
                "atom_id": p.get("id"),
                "kind": "policy_violation",
                "severity": "high" if enforcement == "block" else "medium",
                "evidence": p.get("summary") or "",
            }
        )
    return out


def _pattern_matches_file(pattern: str, path: str) -> bool:
    try:
        return re.search(pattern, path) is not None
    except re.error:
        return pattern in path


async def _risk_overlay(*, org_id: int, files: list[str]) -> list[dict[str, Any]]:
    if not files:
        return []
    client = await neo4j()
    rows = await client.read(
        """
        UNWIND $files AS path
        MATCH (c:CodeAtom {path: path})
        WHERE c.org_id = $org_id
        OPTIONAL MATCH (d:DependencyAtom)-[:DEFINED_IN|DEFINES|IMPORTS*0..1]-(c)
          WHERE d.org_id = $org_id
        OPTIONAL MATCH (d)-[:INTRODUCES_RISK|MAPS_TO*1..2]->(e:ExternalIntelAtom)
          WHERE e.org_id = $org_id
        RETURN DISTINCT e {.id, .source_system, .confidence,
                           .event_time, .summary, .payload} AS intel
        LIMIT 20
        """,
        {"org_id": org_id, "files": files},
    )
    out = []
    for r in rows:
        e = r["intel"]
        if not e:
            continue
        e = decode_stored_payload(e)
        sev = (e.get("payload") or {}).get("severity", "medium")
        out.append(
            {
                "atom_id": e.get("id"),
                "kind": "introduces_known_risk",
                "severity": sev,
                "evidence": (e.get("payload") or {}).get("title")
                or e.get("summary")
                or "",
            }
        )
    return out


async def _decision_precedent(
    *, org_id: int, summary: str, files: list[str]
) -> list[dict[str, Any]]:
    if not summary:
        return []
    vectors = await embedder().embed([summary])
    if not vectors:
        return []
    qv = vectors[0]
    client = await neo4j()
    rows = await client.read(
        """
        CALL db.index.vector.queryNodes('atom_embedding', 10, $qv)
        YIELD node, score
        WITH node AS d, score
        WHERE d.org_id = $org_id
          AND d.type = 'decision'
          AND d.superseded_by IS NULL
        OPTIONAL MATCH (d)<-[:HAS_DECISION]-(c:ChangeAtom)
          WHERE c.org_id = $org_id
        OPTIONAL MATCH (c)-[:CAUSED_INCIDENT]->(i:IncidentAtom)
          WHERE i.org_id = $org_id
            AND i.event_time >= datetime() - duration({days: 30})
        RETURN d {.id, .source_system, .confidence,
                   .event_time, .summary, .payload} AS dec,
               score, c.id AS change_id, count(i) AS incidents
        """,
        {"org_id": org_id, "qv": qv},
    )
    out = []
    for r in rows:
        dec = r["dec"]
        if not dec or float(r["score"]) < 0.6:
            continue
        dec = decode_stored_payload(dec)
        sev = "high" if r["incidents"] > 0 else "low"
        out.append(
            {
                "atom_id": dec.get("id"),
                "kind": "decision_precedent_incident"
                if r["incidents"] > 0
                else "other",
                "severity": sev,
                "evidence": (dec.get("summary") or "")[:160],
                "similar_change_id": r["change_id"],
                "outcome": "incident" if r["incidents"] > 0 else "clean",
                "similarity": float(r["score"]),
            }
        )
    return out


async def _plan_conformance(
    *, summary: str, intent_summary: str | None
) -> list[dict[str, Any]]:
    if not summary or not intent_summary:
        return []
    vectors = await embedder().embed([summary, intent_summary])
    if len(vectors) < 2:
        return []
    a, b = vectors[0], vectors[1]
    # cosine similarity
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = sum(x * x for x in a) ** 0.5 or 1.0
    nb = sum(y * y for y in b) ** 0.5 or 1.0
    cos = dot / (na * nb)
    if cos < 0.4:
        return [
            {
                "atom_id": None,
                "kind": "drift_from_intent",
                "severity": "medium",
                "evidence": f"cosine(intent, action_summary)={cos:.3f} < 0.4",
            }
        ]
    return []


async def _agent_track_record(*, org_id: int, agent_id: str) -> list[dict[str, Any]]:
    client = await neo4j()
    rows = await client.read(
        """
        MATCH (v:VerificationAtom)
        WHERE v.org_id = $org_id
          AND coalesce(v.agent_id, '') = $aid
          AND v.event_time >= datetime() - duration({days: 60})
        WITH count(v) AS n,
             count(CASE WHEN v.verdict = 'block' THEN 1 END) AS blocked
        RETURN n, blocked
        """,
        {"org_id": org_id, "aid": agent_id},
    )
    if not rows or rows[0]["n"] == 0:
        return []
    block_rate = rows[0]["blocked"] / max(1, rows[0]["n"])
    if block_rate >= 0.3:
        return [
            {
                "atom_id": None,
                "kind": "agent_low_track_record",
                "severity": "medium",
                "evidence": f"agent {agent_id} has block_rate={block_rate:.2f} over last 60d",
            }
        ]
    return []


# Weights from addendum §1.2.
_WEIGHTS = {
    "policy_violation": 0.30,
    "introduces_known_risk": 0.25,
    "decision_precedent_incident": 0.20,
    "drift_from_intent": 0.15,
    "no_human_review": 0.10,
    "agent_low_track_record": 0.10,
    "other": 0.05,
}


def _aggregate_score(reasons: list[dict[str, Any]], human_in_the_loop: bool) -> float:
    penalty = 0.0
    for r in reasons:
        kind = r["kind"]
        sev = r.get("severity", "medium")
        sev_w = {"low": 0.25, "medium": 0.5, "high": 0.8, "critical": 1.0}[sev]
        penalty += _WEIGHTS.get(kind, 0.05) * sev_w
    if not human_in_the_loop:
        penalty += _WEIGHTS["no_human_review"] * 0.5
    return max(0.0, 1.0 - min(1.0, penalty))


def _band(score: float, reasons: list[dict[str, Any]]) -> str:
    if any(r.get("severity") == "critical" for r in reasons) or score < 0.5:
        return "block"
    if score < 0.8:
        return "warn"
    return "approve"


async def _emit_verification_atom(*, settings: Any, payload: dict[str, Any]) -> str:
    """Write VerificationAtom via the bus (invariant 2)."""
    producer = AIOKafkaProducer(
        bootstrap_servers=settings.REDPANDA_BOOTSTRAP,
        value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
        key_serializer=lambda k: str(k).encode("utf-8") if k else None,
        acks="all",
        enable_idempotence=True,
    )
    await producer.start()
    try:
        await producer.send_and_wait(
            "atoms.verification", value=payload, key=str(payload["org_id"])
        )
    finally:
        await producer.stop()
    return payload["id"]


async def _emit_provenance_atom(*, settings: Any, payload: dict[str, Any]) -> str:
    """Write ProvenanceAtom via the bus."""
    producer = AIOKafkaProducer(
        bootstrap_servers=settings.REDPANDA_BOOTSTRAP,
        value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
        key_serializer=lambda k: str(k).encode("utf-8") if k else None,
        acks="all",
        enable_idempotence=True,
    )
    await producer.start()
    try:
        await producer.send_and_wait(
            "atoms.provenance", value=payload, key=str(payload["org_id"])
        )
    finally:
        await producer.stop()
    return payload["id"]


def _compute_compliance_controls(
    *, has_policies: bool, has_verification: bool, has_human_review: bool
) -> list[str]:
    """Return compliance control IDs that this verify action provides evidence for."""
    controls: list[str] = []
    if has_verification:
        controls.append("CC8.1")  # SOC 2 Change Management
        controls.append("A.8.32")  # ISO 27001 Change Management
        controls.append("PI1.1")  # SOC 2 Processing Integrity
    if has_policies:
        controls.append("CC7.2")  # SOC 2 Monitoring
        controls.append("A.8.9")  # ISO 27001 Configuration Management
    if has_human_review:
        controls.append("Art.14")  # EU AI Act Human Oversight
    controls.append("Art.12")  # EU AI Act Record-Keeping (always)
    controls.append("Art.13")  # EU AI Act Transparency (always with verify)
    return sorted(set(controls))


async def build(req: AssembleRequest) -> ContextBundle:
    settings = get_settings()
    inputs = req.inputs
    t0 = time.perf_counter()
    missing = [
        name
        for name in ("change_id", "agent", "proposed_action")
        if name not in inputs or inputs.get(name) in (None, "")
    ]
    if missing:
        return _missing_input_bundle(req=req, missing=missing, started_at=t0)
    change_id = str(inputs["change_id"])
    raw_agent = inputs["agent"]
    raw_proposed = inputs["proposed_action"]
    if not isinstance(raw_agent, dict) or not isinstance(raw_proposed, dict):
        invalid = []
        if not isinstance(raw_agent, dict):
            invalid.append("agent")
        if not isinstance(raw_proposed, dict):
            invalid.append("proposed_action")
        return _missing_input_bundle(req=req, missing=invalid, started_at=t0)
    agent = raw_agent
    proposed = raw_proposed
    explain = bool(inputs.get("explain"))

    change = await fetch_change(org_id=req.org_id, change_id=change_id)
    intent_summary = None
    if change:
        # Pull HAS_INTENT atom summary
        client = await neo4j()
        rows = await client.read(
            """
            MATCH (c:ChangeAtom {id: $cid})-[:HAS_INTENT]->(i:IntentAtom)
            WHERE c.org_id = $org_id AND i.org_id = $org_id
            RETURN i.summary AS s LIMIT 1
            """,
            {"cid": change_id, "org_id": req.org_id},
        )
        intent_summary = rows[0]["s"] if rows else None

    files = list(proposed.get("files") or [])
    summary = proposed.get("summary") or ""
    agent_id = agent.get("id", "")
    hil = bool(agent.get("human_in_the_loop"))

    pol, risk, prec, drift, atrk = await asyncio.gather(
        _policy_match(org_id=req.org_id, files=files),
        _risk_overlay(org_id=req.org_id, files=files),
        _decision_precedent(org_id=req.org_id, summary=summary, files=files),
        _plan_conformance(summary=summary, intent_summary=intent_summary),
        _agent_track_record(org_id=req.org_id, agent_id=agent_id),
    )
    reasons = [*pol, *risk, *prec, *drift, *atrk]
    if not hil:
        reasons.append(
            {
                "atom_id": None,
                "kind": "no_human_review",
                "severity": "medium",
                "evidence": f"agent.kind={agent.get('kind')}, human_in_the_loop=false",
            }
        )

    score = _aggregate_score(reasons, hil)
    verdict = _band(score, reasons)
    precedent_change_ids = [
        r["similar_change_id"] for r in prec if r.get("similar_change_id")
    ]

    narrative: str | None = None
    explain_report: dict[str, Any] = {}
    if explain:
        allowed = {r["atom_id"] for r in reasons if r.get("atom_id")}
        if change:
            allowed.add(change["id"])
        narrative, explain_report = await gcr_loop(
            org_id=req.org_id,
            facts=[
                {"atom_id": r.get("atom_id"), "summary": r.get("evidence")}
                for r in reasons
            ],
            allowed_atom_ids=allowed,
            user_question=f"Why this {verdict}?",
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    proposed_action_hash = hashlib.sha256(
        json.dumps(proposed, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()

    verification_id = str(ULID())
    atom_payload = {
        "id": verification_id,
        "org_id": req.org_id,
        "change_id": change_id,
        "change_id_confidence": 1.0,
        "type": "verification",
        "schema_version": "atom.v1",
        "source_system": "brain-assembler:agent_verify",
        "detection_method": "deterministic" if not explain else "llm-critic-passed",
        "confidence": 1.0,
        "evidence": (narrative or "")[:512] if narrative else None,
        "payload": {
            "agent_id": agent_id,
            "agent_kind": agent.get("kind", "custom"),
            "proposed_action_kind": proposed.get("kind", "code_edit"),
            "proposed_action_summary": summary,
            "verdict": verdict,
            "score": score,
            "reasons": reasons,
            "precedent_change_ids": precedent_change_ids,
            "explain_used": explain,
            "explain_narrative": narrative,
            "human_in_the_loop": hil,
            "latency_ms": elapsed_ms,
            "proposed_action_hash": proposed_action_hash,
        },
    }

    try:
        await _emit_verification_atom(settings=settings, payload=atom_payload)
    except Exception as exc:  # pragma: no cover
        explain_report["bus_emit_error"] = str(exc)

    # Emit ProvenanceAtom capturing the full context chain.
    context_atom_ids = [r["atom_id"] for r in reasons if r.get("atom_id")]
    policy_ids_active = [r["atom_id"] for r in pol if r.get("atom_id")]
    provenance_id = str(ULID())
    provenance_payload = {
        "id": provenance_id,
        "org_id": req.org_id,
        "change_id": change_id,
        "change_id_confidence": 1.0,
        "type": "provenance",
        "schema_version": "atom.v1",
        "source_system": "brain-assembler:agent_verify",
        "detection_method": "deterministic",
        "confidence": 1.0,
        "payload": {
            "agent_id": agent_id,
            "agent_kind": agent.get("kind", "custom"),
            "trigger": "pr_event",
            "prompt_template_hash": hashlib.sha256(
                b"agent_verify_v1"
            ).hexdigest(),
            "prompt_template_version": "1.0.0",
            "policy_ids_active": policy_ids_active,
            "context_atom_ids": context_atom_ids,
            "model_id": settings.LITELLM_GENERATOR if explain else "deterministic",
            "retrieval_strategy": "agent_verify",
            "output_kind": "recommendation",
            "output_hash": hashlib.sha256(
                json.dumps(
                    {"verdict": verdict, "score": score}, sort_keys=True
                ).encode()
            ).hexdigest(),
            "output_summary": f"verdict={verdict} score={score:.3f}",
            "files_touched": files,
            "human_reviewer": None,
            "human_verdict": "pending" if not hil else "approved",
            "oversight_model": "human_in_the_loop" if hil else "autonomous",
            "latency_ms": elapsed_ms,
        },
    }

    # CONSUMED_CONTEXT and APPLIED_POLICY edges (emitted as metadata on the
    # provenance payload so downstream linkers can materialise them in Neo4j).
    provenance_edges: list[dict[str, str]] = []
    for aid in context_atom_ids:
        provenance_edges.append({
            "src_id": provenance_id,
            "dst_id": aid,
            "type": "CONSUMED_CONTEXT",
        })
    for pid in policy_ids_active:
        provenance_edges.append({
            "src_id": provenance_id,
            "dst_id": pid,
            "type": "APPLIED_POLICY",
        })
    provenance_payload["edges"] = provenance_edges

    try:
        await _emit_provenance_atom(settings=settings, payload=provenance_payload)
    except Exception as exc:  # pragma: no cover
        _log.warning("provenance emit failed: %s", exc)
        explain_report["provenance_emit_error"] = str(exc)

    compliance_controls = _compute_compliance_controls(
        has_policies=len(pol) > 0,
        has_verification=True,
        has_human_review=hil,
    )

    items = [
        ContextItem(
            atom_id=str(r.get("atom_id") or r["kind"]),
            type=r["kind"],
            summary=r.get("evidence"),
            score=score,
            payload=r,
        )
        for r in reasons
    ]
    provenance = [
        Provenance(
            atom_id=str(r["atom_id"]),
            source_system="agent_verify",
            confidence=1.0,
            snippet=r.get("evidence"),
        )
        for r in reasons
        if r.get("atom_id")
    ]
    bundle = ContextBundle(
        org_id=req.org_id,
        strategy="agent_verify",
        items=items,
        provenance=provenance,
        extras={
            "verification_id": verification_id,
            "verdict": verdict,
            "score": score,
            "reasons": reasons,
            "precedent": [
                {
                    "change_id": r["similar_change_id"],
                    "outcome": r.get("outcome"),
                    "similarity": r.get("similarity"),
                }
                for r in prec
                if r.get("similar_change_id")
            ],
            "narrative": narrative,
            "explain_report": explain_report,
            "provenance_summary": {
                "policies_checked": len(pol),
                "risks_checked": len(risk),
                "precedents_checked": len(prec),
                "latency_ms": elapsed_ms,
            },
            "provenance_id": provenance_id,
            "compliance_controls_satisfied": compliance_controls,
            "verdict_": verdict,  # legacy alias if any client looks
            "change_id": change_id,
        },
        latency_ms=elapsed_ms,
        cache_hit=False,
        degraded=False,
        cite_atom_ids=[r["atom_id"] for r in reasons if r.get("atom_id")],
    )
    return bundle
