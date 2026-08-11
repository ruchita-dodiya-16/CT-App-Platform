"""GET /agent-actions — agent-provenance compliance report.

Returns the cross-agent provenance report. Every successful response also
appends one row to the per-org Merkle audit chain so governance dashboards
can prove the data they consumed came from a tamper-evident source. The
``chain_hash`` is echoed in the response body for receipt / verification.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_access, require_org_access
from brain_api.governance.audit import audit_writer
from brain_api.governance.rbac import maybe_enforce_repo_scope
from brain_api.neo4j_client import neo4j_client

router = APIRouter(prefix="/agent-actions", tags=["agent-actions"])


@router.get("")
async def list_agent_actions(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    org_id: Annotated[int | None, Query(alias="org_id")] = None,
    org: Annotated[int | None, Query()] = None,
    since: Annotated[str | None, Query(description="ISO8601 or relative '90d'")] = None,
    human_review: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> dict[str, Any]:
    """Returns Changes touched by an AI agent in `since` window.

    `human_review=false` filters to only Changes where no human reviewed.

    Accepts both ``org_id`` (canonical) and ``org`` (legacy alias) so older
    callers do not break while the platform proxy migrates.
    """
    requested_org = org_id if org_id is not None else org
    resolved_org = require_org_access(claims, requested_org or claims.org_id)
    require_access(claims, "governance", "read")
    since_iso = since or "1970-01-01T00:00:00Z"
    if since and since.endswith("d") and since[:-1].isdigit():
        # "90d" → relative window
        from datetime import UTC, datetime, timedelta

        days = int(since[:-1])
        since_iso = (datetime.now(UTC) - timedelta(days=days)).isoformat()

    # toString() on Neo4j DateTime is required: ``neo4j.time.DateTime`` is not
    # natively JSON-serializable and Pydantic's FastAPI response serializer
    # rejects it (PydanticSerializationError). Stringifying keeps the value
    # ISO-8601 and makes the route work without a custom encoder layer.
    # Aggregations + ORDER BY on the underlying node only work if the
    # aggregation happens inside a WITH (so ``c`` is still in scope when we
    # sort). Returning an aggregation directly invalidates ``c`` for ORDER BY.
    cypher = """
        MATCH (c:ChangeAtom)-[:PRODUCED_BY_AGENT]->(a:AgentAtom)
        WHERE c.org_id = $org_id
          AND c.event_time >= datetime($since_iso)
        OPTIONAL MATCH (c)-[:HAS_REVIEW]->(r:ReviewAtom)
        WHERE r.org_id = $org_id AND r.is_human = true
        WITH
            c,
            collect(DISTINCT a {.agent_id, .kind, .version, .human_in_the_loop}) AS agents,
            count(r) AS human_review_count
        WHERE $human_review_filter IS NULL OR
              ($human_review_filter = true AND human_review_count > 0) OR
              ($human_review_filter = false AND human_review_count = 0)
        ORDER BY c.event_time DESC
        RETURN
            c.id AS change_id,
            c.title AS title,
            c.status AS status,
            c.readiness_band AS readiness_band,
            toString(c.event_time) AS event_time,
            agents,
            human_review_count
        LIMIT $limit
    """
    params: dict[str, Any] = {
        "org_id": resolved_org,
        "since_iso": since_iso,
        "human_review_filter": human_review,
        "limit": limit,
    }
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims, node_alias="c")
    params.update(scope_params)
    client = await neo4j_client()
    rows = await client.run_read(cypher, params, require_org_filter=False)

    # Append a tamper-evident receipt for the read so the governance UI can
    # cite a chain_hash next to the cross-agent report.
    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=resolved_org,
        actor=claims.sub,
        surface="GET /v1/agent-actions",
        payload={
            "since": since_iso,
            "human_review": human_review,
            "limit": limit,
            "result_count": len(rows),
        },
        request_id=claims.request_id,
    )

    return {
        "items": rows,
        "count": len(rows),
        "since": since_iso,
        "chain_hash": chain_hash,
    }
