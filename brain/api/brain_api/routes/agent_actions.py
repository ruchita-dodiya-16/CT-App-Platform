"""GET /agent-actions — agent-provenance compliance report."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from brain_api.dependencies.auth import get_jwt_claims, require_org_access
from brain_api.neo4j_client import neo4j_client

router = APIRouter(prefix="/agent-actions", tags=["agent-actions"])


@router.get("")
async def list_agent_actions(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    org: Annotated[int | None, Query()] = None,
    since: Annotated[str | None, Query(description="ISO8601 or relative '90d'")] = None,
    human_review: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> dict[str, Any]:
    """Returns Changes touched by an AI agent in `since` window.

    `human_review=false` filters to only Changes where no human reviewed.
    """
    org_id = require_org_access(claims, org or claims.org_id)
    since_iso = since or "1970-01-01T00:00:00Z"
    if since and since.endswith("d") and since[:-1].isdigit():
        # "90d" → relative window
        from datetime import UTC, datetime, timedelta

        days = int(since[:-1])
        since_iso = (datetime.now(UTC) - timedelta(days=days)).isoformat()

    cypher = """
        MATCH (c:ChangeAtom)-[:PRODUCED_BY_AGENT]->(a:AgentAtom)
        WHERE c.org_id = $org_id
          AND c.event_time >= datetime($since_iso)
        OPTIONAL MATCH (c)-[:HAS_REVIEW]->(r:ReviewAtom)
        WHERE r.org_id = $org_id AND r.is_human = true
        WITH c, a, count(r) AS human_review_count
        WHERE $human_review_filter IS NULL OR
              ($human_review_filter = true AND human_review_count > 0) OR
              ($human_review_filter = false AND human_review_count = 0)
        RETURN
            c.id AS change_id,
            c.title AS title,
            c.status AS status,
            c.readiness_band AS readiness_band,
            c.event_time AS event_time,
            collect(DISTINCT a {.agent_id, .kind, .version, .human_in_the_loop}) AS agents,
            human_review_count
        ORDER BY c.event_time DESC
        LIMIT $limit
    """
    params = {
        "org_id": org_id,
        "since_iso": since_iso,
        "human_review_filter": human_review,
        "limit": limit,
    }
    client = await neo4j_client()
    rows = await client.run_read(cypher, params, require_org_filter=False)
    return {"items": rows, "count": len(rows), "since": since_iso}
