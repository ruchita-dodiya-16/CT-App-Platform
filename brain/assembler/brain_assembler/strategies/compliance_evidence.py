"""compliance_evidence — assembler strategy for compliance evidence collection.

Uses the same ``run_pipeline`` pattern as existing strategies.  The strategy:
  - Resolves the requested framework and time window
  - Expands the graph to collect all relevant atoms per control mapping
  - Reranks evidence items by relevance to each control
  - Assembles a ContextBundle with compliance-specific extras
"""

from __future__ import annotations

from typing import Any

from brain_assembler.compliance.nl_query import translate_question
from brain_assembler.clients import neo4j
from brain_assembler.config import get_settings
from brain_assembler.graph_util import decode_stored_payload
from brain_assembler.pipeline import run_pipeline
from brain_assembler.types import AssembleRequest, ContextBundle, ContextItem, Provenance


async def _resolve(req: AssembleRequest) -> dict[str, Any]:
    return {
        "framework": req.inputs.get("framework", "soc2"),
        "since_iso": req.inputs.get("since_iso", "1970-01-01T00:00:00Z"),
        "scope_repo": req.inputs.get("scope_repo"),
        "scope_change_ids": req.inputs.get("scope_change_ids", []),
        "narratives": req.inputs.get("narratives", False),
        "remediation": req.inputs.get("remediation", False),
    }


async def _expand_graph(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    """Collect verification, governance, review, and provenance atoms."""
    client = await neo4j()

    where = ["v.org_id = $org_id", "v.event_time >= datetime($since_iso)"]
    params: dict[str, Any] = {"org_id": req.org_id, "since_iso": anchor["since_iso"]}
    if anchor.get("scope_repo"):
        where.append("c.repo = $repo")
        params["repo"] = anchor["scope_repo"]

    cypher = (
        "MATCH (c:ChangeAtom)-[:HAS_VERIFICATION]->(v:VerificationAtom) "
        "WHERE " + " AND ".join(where) + " "
        "WITH c, v ORDER BY v.event_time DESC LIMIT 200 "
        "OPTIONAL MATCH (c)-[:HAS_REVIEW]->(r:ReviewAtom) "
        "WHERE r.org_id = $org_id "
        "OPTIONAL MATCH (c)-[:HAS_PLAN_CHECK]->(g:GovernanceTraceAtom) "
        "WHERE g.org_id = $org_id "
        "OPTIONAL MATCH (c)-[:PRODUCED_BY_AGENT]->(a:AgentAtom) "
        "WHERE a.org_id = $org_id "
        "RETURN v {.id, .type, .source_system, .confidence, .event_time, "
        ".summary, .change_id, .payload} AS atom, "
        "c.id AS parent_change_id, "
        "collect(DISTINCT r.id) AS review_ids, "
        "collect(DISTINCT g.id) AS governance_ids, "
        "collect(DISTINCT a.id) AS agent_ids"
    )
    rows = await client.read(cypher, params)
    out: list[dict[str, Any]] = []
    for r in rows:
        atom = r["atom"]
        if not atom:
            continue
        atom = decode_stored_payload(atom)
        atom["atom_id"] = atom.get("id")
        atom["review_ids"] = r.get("review_ids", [])
        atom["governance_ids"] = r.get("governance_ids", [])
        atom["agent_ids"] = r.get("agent_ids", [])
        out.append(atom)
    return out


async def _expand_vector(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    """Provenance atoms via graph traversal (not vector search)."""
    client = await neo4j()
    rows = await client.read(
        """
        MATCH (p:ProvenanceAtom)
        WHERE p.org_id = $org_id
          AND p.event_time >= datetime($since_iso)
          AND p.superseded_by IS NULL
        RETURN p {.id, .type, .source_system, .confidence, .event_time,
                  .summary, .change_id, .payload} AS atom
        ORDER BY p.event_time DESC LIMIT 200
        """,
        {"org_id": req.org_id, "since_iso": anchor["since_iso"]},
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        atom = r["atom"]
        if atom:
            atom = decode_stored_payload(atom)
            atom["atom_id"] = atom.get("id")
            out.append(atom)
    return out


async def _expand_time(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    """Policy atoms for control mapping context."""
    client = await neo4j()
    rows = await client.read(
        """
        MATCH (p:PolicyAtom)
        WHERE p.org_id = $org_id
          AND p.superseded_by IS NULL
        RETURN p {.id, .type, .source_system, .confidence, .event_time,
                  .summary, .payload} AS atom
        ORDER BY p.event_time DESC LIMIT 100
        """,
        {"org_id": req.org_id},
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        atom = r["atom"]
        if atom:
            atom = decode_stored_payload(atom)
            atom["atom_id"] = atom.get("id")
            out.append(atom)
    return out


async def build(req: AssembleRequest) -> ContextBundle:
    settings = get_settings()
    if req.inputs.get("kind") == "nl_answer":
        started_framework = req.inputs.get("framework")
        question = str(req.inputs.get("question") or "").strip()
        result = await translate_question(
            org_id=req.org_id,
            question=question,
            framework=started_framework,
        )
        rows = result.get("rows") or []
        items = [
            ContextItem(
                atom_id=str(row.get("atom_id") or row.get("id") or f"row_{idx}"),
                type="nl_query_result",
                summary=str(row)[:500],
                score=1.0,
                payload=row,
            )
            for idx, row in enumerate(rows[:50])
            if isinstance(row, dict)
        ]
        provenance = [
            Provenance(
                atom_id=item.atom_id,
                source_system="compliance_nl_query",
                confidence=1.0,
                snippet=item.summary,
            )
            for item in items
        ]
        return ContextBundle(
            org_id=req.org_id,
            strategy=req.strategy,
            items=items,
            provenance=provenance,
            extras={
                "kind": "nl_answer",
                "framework": started_framework,
                "question": question,
                "answer": result.get("explanation") or "",
                "cypher_used": result.get("cypher"),
                "result_count": len(rows),
                "error": result.get("error"),
                "gcr_report": result.get("gcr_report"),
            },
            degraded=bool(result.get("error")),
            cite_atom_ids=[item.atom_id for item in items],
        )

    return await run_pipeline(
        req=req,
        resolve=_resolve,
        expand_graph=_expand_graph,
        expand_vector=_expand_vector,
        expand_time=_expand_time,
        rerank_query="compliance evidence collection",
        timeout_ms=settings.BRAIN_ASSEMBLER_COMPLIANCE_TIMEOUT_MS,
        budget_tokens=8000,
        extras={
            "framework": req.inputs.get("framework", "soc2"),
            "narratives": req.inputs.get("narratives", False),
            "remediation": req.inputs.get("remediation", False),
        },
    )
