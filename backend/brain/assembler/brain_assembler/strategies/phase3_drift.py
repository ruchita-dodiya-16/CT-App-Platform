"""phase3_drift — baseline-at-version-N + drift inputs.

Replaces the file-system baseline read in Phase 3 drift with a Brain query.
Returns the baseline ThreatModel atoms + the current Change-scoped threats so
the drift engine can compute set difference.
"""

from __future__ import annotations

from typing import Any

from brain_assembler.clients import neo4j
from brain_assembler.config import get_settings
from brain_assembler.graph_util import decode_stored_payload
from brain_assembler.pipeline import run_pipeline
from brain_assembler.types import AssembleRequest, ContextBundle


async def _resolve(req: AssembleRequest) -> dict[str, Any]:
    return {
        "project_id": req.inputs.get("project_id"),
        "baseline_change_id": req.inputs.get("baseline_change_id"),
        "current_change_id": req.inputs.get("current_change_id"),
    }


async def _expand_graph(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    client = await neo4j()
    out: list[dict[str, Any]] = []
    cypher = """
        MATCH (c:ChangeAtom {id: $cid})-[:INTRODUCES_RISK]->(t:Atom)
        WHERE c.org_id = $org_id AND t.org_id = $org_id
        RETURN t {.id, .type, .source_system, .confidence,
                   .event_time, .summary, .change_id, .payload} AS atom,
               $tag AS tag
    """
    for cid, tag in (
        (anchor.get("baseline_change_id"), "baseline"),
        (anchor.get("current_change_id"), "current"),
    ):
        if not cid:
            continue
        rows = await client.read(cypher, {"cid": cid, "org_id": req.org_id, "tag": tag})
        for r in rows:
            atom = r["atom"]
            if atom:
                atom = decode_stored_payload(atom)
                atom["atom_id"] = atom.get("id")
                payload = atom.get("payload") or {}
                payload["drift_tag"] = r["tag"]
                atom["payload"] = payload
                out.append(atom)
    return out


async def _expand_vector(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    return []


async def _expand_time(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    return []


async def build(req: AssembleRequest) -> ContextBundle:
    settings = get_settings()
    return await run_pipeline(
        req=req,
        resolve=_resolve,
        expand_graph=_expand_graph,
        expand_vector=_expand_vector,
        expand_time=_expand_time,
        rerank_query=req.inputs.get("project_id") or "phase3 drift",
        timeout_ms=int(settings.BRAIN_ASSEMBLER_PR_TIMEOUT_MS * 2),
        budget_tokens=8000,
    )
