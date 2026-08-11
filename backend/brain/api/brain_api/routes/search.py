"""POST /v1/search — pure-vector semantic search across atoms.

This is the production NL-search endpoint used by ``brain.query`` (MCP). It
sits between two existing surfaces:

* ``POST /v1/query`` is a *structured* DSL — it returns the most recent atoms
  matching strict filters and historically ignored any free-text input.
* ``POST /v1/context`` with ``strategy=slack_qa`` runs a richer assembler
  pipeline (vector + graph hop + LLM narrative) but is biased toward
  Slack discussion atoms and takes longer.

For "find atoms related to X" style requests we want raw cosine-similarity
ranking across *all* atom types (code, decision, function, change, …) with
no narrative overhead. We do this in two hops:

  1. POST the query to ``brain-embedder`` to get a 1024-d vector.
  2. Call Neo4j's HNSW vector index ``atom_embedding`` (``Atom.embedding``)
     to pull the top-K nearest atoms in a single Cypher query, plus the
     org_id filter and optional atom_type filter.

p95 latency on a warm system is ~80ms (~30ms embed, ~40ms neo4j vector
+ projection overhead).
"""

from __future__ import annotations

from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from brain_api.config import get_settings
from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_access, require_org_access
from brain_api.governance.rbac import maybe_enforce_channel_scope, maybe_enforce_repo_scope
from brain_api.graph_payload import wire_ready_record
from brain_api.logging_config import get_logger
from brain_api.neo4j_client import neo4j_client
from brain_api.view_model import attach_display, attach_timeline_display

router = APIRouter(prefix="/search", tags=["search"])
_log = get_logger(__name__)


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2048)
    org_id: int = Field(..., ge=1)
    limit: int = Field(default=10, ge=1, le=100)
    atom_types: list[str] | None = Field(
        default=None,
        description="Restrict to these atom types (e.g. ['code','decision']).",
    )
    min_score: float = Field(default=0.0, ge=0.0, le=1.0)


async def _embed(text: str) -> list[float]:
    s = get_settings()
    async with httpx.AsyncClient(timeout=5.0) as http:
        resp = await http.post(
            f"{s.BRAIN_EMBEDDER_URL}/embed",
            json={"text": text},
        )
        resp.raise_for_status()
        vectors = resp.json().get("vectors") or []
        if not vectors or not vectors[0]:
            raise HTTPException(502, "embedder returned no vector")
        return vectors[0]


@router.post("")
async def search(
    body: SearchRequest,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    org_id = require_org_access(claims, body.org_id)
    require_access(claims, "governance", "read")

    try:
        qv = await _embed(body.query)
    except httpx.RequestError as exc:
        _log.warning("search.embedder_unreachable", err=str(exc))
        raise HTTPException(503, f"embedder unreachable: {exc}") from None

    # Neo4j's vector index returns the top-K by cosine similarity. The
    # filter (org_id, type, superseded) is applied AFTER the ANN scan, so
    # we over-fetch generously and let the post-filter narrow it down. We
    # also over-fetch when type filters are set so the post-filter still
    # has body.limit results in the common case.
    base_overfetch = 100 if body.atom_types else max(body.limit * 4, 40)
    overfetch = max(body.limit, min(base_overfetch, 500))

    cypher_filter = ""
    params: dict[str, Any] = {
        "qv": qv,
        "org_id": org_id,
        "k": overfetch,
        "min_score": body.min_score,
    }
    if body.atom_types:
        cypher_filter = " AND n.type IN $atom_types"
        params["atom_types"] = [t.lower() for t in body.atom_types]

    cypher = (
        "CALL db.index.vector.queryNodes('atom_embedding', $k, $qv) "
        "YIELD node AS n, score "
        "WHERE n.org_id = $org_id "
        "  AND coalesce(n.superseded_by, '') = '' "
        "  AND score >= $min_score"
        + cypher_filter
        + " RETURN n {.*} AS atom, score "
        "ORDER BY score DESC "
        "LIMIT $limit"
    )
    params["limit"] = body.limit
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims)
    params.update(scope_params)
    cypher, scope_params = maybe_enforce_channel_scope(cypher, claims)
    params.update(scope_params)

    client = await neo4j_client()
    rows = await client.run_read(cypher, params, require_org_filter=False)

    items: list[dict[str, Any]] = []
    for r in rows:
        atom = wire_ready_record(r["atom"])
        # Strip the embedding vector — clients don't need 1024 floats per
        # item and the payload bloat blows the MCP token budget.
        atom.pop("embedding", None)
        atom["score"] = float(r["score"])
        if str(atom.get("type") or "").lower() == "change":
            attach_display(atom)
        else:
            attach_timeline_display(atom)
        items.append(atom)

    return {
        "items": items,
        "count": len(items),
        "query": body.query,
    }
