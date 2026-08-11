"""GET /decisions — Decision Ledger query API."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_org_access
from brain_api.graph_payload import wire_ready_record
from brain_api.neo4j_client import neo4j_client

router = APIRouter(prefix="/decisions", tags=["decisions"])


@router.get("")
async def list_decisions(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    service: Annotated[str | None, Query()] = None,
    topic: Annotated[str | None, Query()] = None,
    actor: Annotated[str | None, Query()] = None,
    repo: Annotated[str | None, Query()] = None,
    change_id: Annotated[str | None, Query()] = None,
    since_iso: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> dict[str, Any]:
    org_id = require_org_access(claims, claims.org_id)
    where = ["d.org_id = $org_id", "d.superseded_by IS NULL"]
    params: dict[str, Any] = {"org_id": org_id, "limit": limit}
    if service:
        where.append("d.service = $service")
        params["service"] = service
    if topic:
        where.append("d.topic = $topic")
        params["topic"] = topic
    if actor:
        where.append("d.actor = $actor")
        params["actor"] = actor
    if repo:
        where.append("d.repo = $repo")
        params["repo"] = repo
    if change_id:
        where.append("d.change_id = $change_id")
        params["change_id"] = change_id
    if since_iso:
        where.append("d.event_time >= datetime($since_iso)")
        params["since_iso"] = since_iso
    cypher = (
        "MATCH (d:DecisionAtom) WHERE "
        + " AND ".join(where)
        + " RETURN d {.*} AS decision ORDER BY d.event_time DESC LIMIT $limit"
    )
    client = await neo4j_client()
    rows = await client.run_read(cypher, params, require_org_filter=False)
    return {
        "items": [wire_ready_record(r["decision"]) for r in rows],
        "count": len(rows),
    }
