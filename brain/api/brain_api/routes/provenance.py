"""Provenance lineage endpoints — Brain internal API.

GET /changes/{change_id}/provenance — Cypher walk of ProvenanceAtom lineage
GET /agent-actions/{agent_id}/lineage — ProvenanceAtom trail for a specific agent
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from neo4j.time import DateTime as Neo4jDateTime

from brain_api.config import get_settings
from brain_api.dependencies.auth import get_jwt_claims, require_org_access
from brain_api.governance.audit import audit_writer
from brain_api.neo4j_client import neo4j_client


def _sanitize(obj: Any) -> Any:
    """Recursively convert neo4j.time.DateTime to ISO-8601 strings."""
    if isinstance(obj, Neo4jDateTime):
        return obj.iso_format()
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(i) for i in obj]
    return obj

router = APIRouter(tags=["provenance"])

_PROVENANCE_LINEAGE_CYPHER = """
MATCH (c:ChangeAtom {id: $change_id})
WHERE c.org_id = $org_id
OPTIONAL MATCH (c)<-[:PRODUCED_OUTPUT]-(prov:ProvenanceAtom)
WHERE prov.org_id = $org_id AND prov.superseded_by IS NULL
OPTIONAL MATCH (prov)-[:CONSUMED_CONTEXT]->(ctx)
WHERE ctx.org_id = $org_id
OPTIONAL MATCH (prov)-[:APPLIED_POLICY]->(pol:PolicyAtom)
WHERE pol.org_id = $org_id
OPTIONAL MATCH (prov)-[:REVIEWED_BY_HUMAN]->(reviewer:PersonAtom)
WHERE reviewer.org_id = $org_id
OPTIONAL MATCH (c)-[:HAS_REVIEW]->(review:ReviewAtom)
WHERE review.org_id = $org_id
OPTIONAL MATCH (prov)-[:TRIGGERED_BY]->(parent_prov:ProvenanceAtom)
WHERE parent_prov.org_id = $org_id
OPTIONAL MATCH (prov)-[:CONSUMED_CONTEXT]->(:DiscussionAtom)<-[:HAS_DISCUSSION]-(precedent:ChangeAtom)
WHERE precedent.org_id = $org_id AND precedent.id <> c.id
OPTIONAL MATCH (c)-[:HAS_DISCUSSION]->(:DiscussionAtom)<-[:HAS_DISCUSSION]-(discussion_precedent:ChangeAtom)
WHERE discussion_precedent.org_id = $org_id AND discussion_precedent.id <> c.id
RETURN
    c {.*} AS change,
    collect(DISTINCT prov {
        .id, .atom_id, .change_id,
        .agent_id, .agent_kind, .agent_version,
        .trigger, .trigger_ref,
        .prompt_template_hash, .prompt_template_version,
        .model_id, .model_temperature, .retrieval_strategy,
        .output_kind, .output_hash, .output_summary, .files_touched,
        .human_reviewer, .human_verdict, .human_review_timestamp,
        .oversight_model,
        .outcome, .outcome_ref, .outcome_timestamp,
        .latency_ms, .input_tokens, .output_tokens, .cost_usd,
        .created_at
    }) AS provenance_atoms,
    collect(DISTINCT ctx {.atom_id, .type, .summary}) AS context_consumed,
    collect(DISTINCT pol {.atom_id, .name, .version}) AS policies_applied,
    collect(DISTINCT ctx.atom_id) AS context_atom_ids,
    collect(DISTINCT pol.atom_id) AS policy_ids_active,
    collect(DISTINCT precedent.id) + collect(DISTINCT discussion_precedent.id) AS precedent_change_ids,
    collect(DISTINCT reviewer {.atom_id, .name, .email}) +
    collect(DISTINCT review {
        .atom_id,
        name: review.reviewer,
        email: null,
        verdict: review.verdict,
        is_human: review.is_human
    }) AS human_reviewers,
    collect(DISTINCT parent_prov {.atom_id, .agent_id}) AS triggered_by
"""

_AGENT_LINEAGE_CYPHER = """
MATCH (prov:ProvenanceAtom)
WHERE prov.org_id = $org_id
  AND prov.agent_id = $agent_id
  AND prov.superseded_by IS NULL
  AND prov.created_at >= datetime($since_iso)
WITH prov ORDER BY prov.created_at DESC LIMIT $limit
OPTIONAL MATCH (prov)-[:PRODUCED_OUTPUT]->(out)
WHERE out.org_id = $org_id
OPTIONAL MATCH (prov)-[:CONSUMED_CONTEXT]->(ctx)
WHERE ctx.org_id = $org_id
OPTIONAL MATCH (prov)-[:APPLIED_POLICY]->(pol:PolicyAtom)
WHERE pol.org_id = $org_id
RETURN
    prov {
        .atom_id, .agent_id, .agent_kind, .agent_version,
        .trigger, .trigger_ref,
        .model_id, .output_kind, .output_summary,
        .human_verdict, .oversight_model,
        .outcome, .outcome_ref,
        .latency_ms, .input_tokens, .output_tokens, .cost_usd,
        .created_at
    } AS provenance,
    collect(DISTINCT out {.atom_id, .type}) AS outputs,
    collect(DISTINCT ctx {.atom_id, .type}) AS context_consumed,
    collect(DISTINCT pol {.atom_id, .name, .version}) AS policies_applied
"""


def _parse_since(since: str | None) -> str:
    """Convert relative window (e.g. '90d') or ISO-8601 to ISO string."""
    if not since:
        return (datetime.now(UTC) - timedelta(days=90)).isoformat()
    if since.endswith("d") and since[:-1].isdigit():
        days = int(since[:-1])
        return (datetime.now(UTC) - timedelta(days=days)).isoformat()
    return since


def _non_empty(items: list[Any]) -> list[Any]:
    return [
        item
        for item in items
        if item is not None
        and not (isinstance(item, dict) and not any(v is not None for v in item.values()))
    ]


@router.get("/changes/{change_id}/provenance")
async def get_change_provenance(
    change_id: Annotated[str, Path(min_length=1)],
    claims: Annotated[Any, Depends(get_jwt_claims)],
    explain: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    """Full provenance lineage for a change.

    Returns agents that acted, context each consumed, policies active,
    who approved, and outcome. When ``explain=true``, delegates to the
    assembler for an LLM-generated auditor narrative.
    """
    org_id = require_org_access(claims, claims.org_id)
    client = await neo4j_client()

    rows = await client.run_read(
        _PROVENANCE_LINEAGE_CYPHER,
        {"change_id": change_id, "org_id": org_id},
        require_org_filter=False,
    )
    if not rows:
        raise HTTPException(404, "change not found")

    row = rows[0]
    context_consumed = _non_empty(row.get("context_consumed", []))
    policies_applied = _non_empty(row.get("policies_applied", []))
    human_reviewers = _non_empty(row.get("human_reviewers", []))
    triggered_by = _non_empty(row.get("triggered_by", []))
    context_atom_ids = [x for x in row.get("context_atom_ids", []) if x]
    policy_ids_active = [x for x in row.get("policy_ids_active", []) if x]
    precedent_change_ids = list(
        dict.fromkeys(x for x in row.get("precedent_change_ids", []) if x)
    )
    provenance_atoms = _non_empty(row.get("provenance_atoms", []))
    for provenance in provenance_atoms:
        if isinstance(provenance, dict):
            provenance["context_atom_ids"] = context_atom_ids
            provenance["policy_ids_active"] = policy_ids_active
            provenance["precedent_change_ids"] = precedent_change_ids
    result: dict[str, Any] = _sanitize({
        "change_id": change_id,
        "change": row.get("change"),
        "provenance_atoms": provenance_atoms,
        "context_consumed": context_consumed,
        "policies_applied": policies_applied,
        "context_atom_ids": context_atom_ids,
        "policy_ids_active": policy_ids_active,
        "precedent_change_ids": precedent_change_ids,
        "human_reviewers": human_reviewers,
        "triggered_by": triggered_by,
    })
    if not result["context_consumed"] and result["policies_applied"]:
        result["context_consumed"] = [
            {
                "atom_id": p.get("atom_id"),
                "type": "policy",
                "summary": p.get("name"),
            }
            for p in result["policies_applied"]
            if p.get("atom_id")
        ]

    if explain:
        narrative = await _fetch_explain_narrative(
            org_id=org_id, change_id=change_id, lineage=result
        )
        result["explain_narrative"] = narrative

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface=f"GET /v1/changes/{change_id}/provenance",
        payload={"change_id": change_id, "explain": explain},
        request_id=claims.request_id,
    )
    result["chain_hash"] = chain_hash
    return result


@router.get("/agent-actions/{agent_id}/lineage")
async def get_agent_lineage(
    agent_id: Annotated[str, Path(min_length=1)],
    claims: Annotated[Any, Depends(get_jwt_claims)],
    since: Annotated[str | None, Query(description="ISO-8601 or relative '90d'")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    """ProvenanceAtom trail for a specific agent across all changes."""
    org_id = require_org_access(claims, claims.org_id)
    since_iso = _parse_since(since)

    client = await neo4j_client()
    rows = await client.run_read(
        _AGENT_LINEAGE_CYPHER,
        {
            "org_id": org_id,
            "agent_id": agent_id,
            "since_iso": since_iso,
            "limit": limit,
        },
        require_org_filter=False,
    )

    items = _sanitize([
        {
            "provenance": r.get("provenance"),
            "outputs": r.get("outputs", []),
            "context_consumed": r.get("context_consumed", []),
            "policies_applied": r.get("policies_applied", []),
        }
        for r in rows
    ])

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface=f"GET /v1/agent-actions/{agent_id}/lineage",
        payload={"agent_id": agent_id, "since": since_iso},
        request_id=claims.request_id,
    )
    return {
        "agent_id": agent_id,
        "since": since_iso,
        "items": items,
        "count": len(items),
        "chain_hash": chain_hash,
    }


async def _fetch_explain_narrative(
    *, org_id: int, change_id: str, lineage: dict[str, Any]
) -> str | None:
    """Delegate to the assembler's compliance_evidence strategy for an LLM narrative."""
    settings = get_settings()
    payload = {
        "org_id": org_id,
        "strategy": "compliance_evidence",
        "actor": "provenance_route",
        "inputs": {
            "kind": "evidence",
            "change_id": change_id,
            "lineage": lineage,
        },
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as http:
            resp = await http.post(
                f"{settings.BRAIN_ASSEMBLER_URL}/assemble", json=payload
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("narrative") or data.get("result")
    except Exception:
        return None
