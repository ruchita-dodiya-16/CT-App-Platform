"""governance — trace aggregation + agent-action roll-up."""

from __future__ import annotations

from typing import Any

from brain_assembler.clients import neo4j
from brain_assembler.config import get_settings
from brain_assembler.graph_util import decode_stored_payload
from brain_assembler.pipeline import run_pipeline
from brain_assembler.types import AssembleRequest, ContextBundle


async def _resolve(req: AssembleRequest) -> dict[str, Any]:
    return {
        "since_iso": req.inputs.get("since_iso", "1970-01-01T00:00:00Z"),
        "repo": req.inputs.get("repo"),
        "verdict": req.inputs.get("verdict"),
    }


async def _expand_graph(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    client = await neo4j()
    where = ["g.org_id = $org_id", "g.event_time >= datetime($since_iso)"]
    params: dict[str, Any] = {"org_id": req.org_id, "since_iso": anchor["since_iso"]}
    if anchor.get("repo"):
        where.append("g.repo = $repo")
        params["repo"] = anchor["repo"]
    if anchor.get("verdict"):
        where.append("g.verdict = $verdict")
        params["verdict"] = anchor["verdict"]
    cypher = (
        "MATCH (g:GovernanceTraceAtom) WHERE "
        + " AND ".join(where)
        + " RETURN g {.id, .type, .source_system, .confidence, .event_time, "
        ".summary, .change_id, .payload} AS atom "
        "ORDER BY g.event_time DESC LIMIT 200"
    )
    rows = await client.read(cypher, params)
    out: list[dict[str, Any]] = []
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
    return []


async def _expand_time(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    """Agent-action roll-up — reused by the dashboard tile."""
    client = await neo4j()
    rows = await client.read(
        """
        MATCH (c:ChangeAtom)-[:PRODUCED_BY_AGENT]->(a:AgentAtom)
        WHERE c.org_id = $org_id
          AND c.event_time >= datetime($since_iso)
        RETURN
            c {.id, .type, .source_system, .confidence, .event_time,
                .summary, .change_id, .payload} AS atom,
            a {.agent_id, .kind, .human_in_the_loop} AS agent
        ORDER BY c.event_time DESC LIMIT 100
        """,
        {"org_id": req.org_id, "since_iso": anchor["since_iso"]},
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        atom = r["atom"]
        if atom:
            atom = decode_stored_payload(atom)
            atom["atom_id"] = atom.get("id")
            payload = atom.get("payload") or {}
            payload["agent"] = r["agent"]
            atom["payload"] = payload
            out.append(atom)
    return out


async def build(req: AssembleRequest) -> ContextBundle:
    settings = get_settings()
    return await run_pipeline(
        req=req,
        resolve=_resolve,
        expand_graph=_expand_graph,
        expand_vector=_expand_vector,
        expand_time=_expand_time,
        rerank_query="governance dashboard rollup",
        timeout_ms=settings.BRAIN_ASSEMBLER_GOV_TIMEOUT_MS,
        budget_tokens=4000,
    )
