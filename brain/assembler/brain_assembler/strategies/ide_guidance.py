"""ide_guidance — V1 plan §8b 'IDE hook guidance'.

Bundle: applicable rules + similar past code + recent findings + Change-scoped
prior decisions. Hard 500ms p95 budget.
"""

from __future__ import annotations

from typing import Any

from brain_assembler.clients import embedder, neo4j
from brain_assembler.config import get_settings
from brain_assembler.graph_util import decode_stored_payload
from brain_assembler.pipeline import (
    fetch_change,
    fetch_change_neighbors,
    run_pipeline,
)
from brain_assembler.types import AssembleRequest, ContextBundle


async def _resolve(req: AssembleRequest) -> dict[str, Any]:
    return {
        "prompt": req.inputs.get("prompt") or req.inputs.get("query", ""),
        "files": req.inputs.get("files", []) or [],
        "change_id": req.inputs.get("change_id"),
        "agent_kind": req.inputs.get("agent_kind"),
    }


async def _expand_graph(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if anchor.get("change_id"):
        out.extend(
            await fetch_change_neighbors(
                org_id=req.org_id, change_id=anchor["change_id"], limit=40
            )
        )

    if anchor.get("files"):
        client = await neo4j()
        rows = await client.read(
            """
            UNWIND $files AS path
            MATCH (p:PolicyAtom)
            WHERE p.org_id = $org_id
              AND p.superseded_by IS NULL
              AND any(g IN coalesce(p.scope_path_glob, []) WHERE path STARTS WITH g)
            RETURN p {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (t:ThreatAtom)-[:DETECTED_IN]->(c:CodeAtom {path: path})
            WHERE t.org_id = $org_id AND c.org_id = $org_id
              AND t.superseded_by IS NULL
              AND t.event_time >= datetime() - duration({days: 30})
            RETURN t {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (ar:ArchitectureRuleAtom)
            WHERE ar.org_id = $org_id
              AND ar.superseded_by IS NULL
              AND any(g IN coalesce(ar.scope_path_glob, []) WHERE path STARTS WITH g)
            RETURN ar {.id, .type, .source_system, .confidence,
                        .event_time, .summary, .change_id, .payload} AS atom
            """,
            {"files": anchor["files"], "org_id": req.org_id},
        )
        for r in rows:
            atom = r["atom"]
            if atom:
                atom = decode_stored_payload(atom)
                atom["atom_id"] = atom.get("id")
                out.append(atom)
    return out


async def _expand_vector(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    prompt = anchor.get("prompt") or ""
    if not prompt:
        return []
    vectors = await embedder().embed([prompt])
    if not vectors:
        return []
    qv = vectors[0]
    client = await neo4j()
    rows = await client.read(
        """
        CALL db.index.vector.queryNodes('atom_embedding', 80, $qv)
        YIELD node, score
        WITH node AS n, score
        WHERE n.org_id IN [0, $org_id]
          AND n.superseded_by IS NULL
          AND n.type IN ['code', 'function', 'decision', 'threat',
                         'architecture_rule', 'policy']
        RETURN n {.id, .type, .source_system, .confidence,
                   .event_time, .summary, .change_id, .payload} AS atom,
               score
        ORDER BY score DESC
        LIMIT 30
        """,
        {"qv": qv, "org_id": req.org_id},
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        atom = r["atom"]
        if atom:
            atom = decode_stored_payload(atom)
            atom["atom_id"] = atom.get("id")
            atom["confidence"] = max(
                float(atom.get("confidence") or 0.5), float(r["score"])
            )
            out.append(atom)
    return out


async def _expand_time(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    return []


async def build(req: AssembleRequest) -> ContextBundle:
    settings = get_settings()
    parent_change = None
    if req.inputs.get("change_id"):
        parent_change = await fetch_change(
            org_id=req.org_id, change_id=req.inputs["change_id"]
        )
    return await run_pipeline(
        req=req,
        resolve=_resolve,
        expand_graph=_expand_graph,
        expand_vector=_expand_vector,
        expand_time=_expand_time,
        rerank_query=req.inputs.get("prompt")
        or req.inputs.get("query")
        or (parent_change or {}).get("title")
        or "ide guidance",
        timeout_ms=settings.BRAIN_ASSEMBLER_IDE_TIMEOUT_MS,
        budget_tokens=4000,
        extras={"parent_change": parent_change},
    )
