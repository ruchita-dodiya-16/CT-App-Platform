"""POST /query — safe Cypher subset OR structured DSL.

We DO NOT accept arbitrary Cypher from clients. Two modes:

  mode=structured  — JSON DSL; we compile to a parameterized Cypher.
  mode=raw_cypher  — admin-only; even then, RBAC regex still applies.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from brain_core.atoms.types import AtomType
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_access, require_org_access
from brain_api.governance.rbac import (
    enforce_org_id,
    maybe_enforce_channel_scope,
    maybe_enforce_repo_scope,
)
from brain_api.graph_payload import wire_ready_record
from brain_api.neo4j_client import neo4j_client

router = APIRouter(prefix="/query", tags=["query"])


class StructuredFilter(BaseModel):
    type: AtomType | None = None
    change_id: str | None = None
    source_system: str | None = None
    since_iso: str | None = None
    limit: int = Field(default=50, ge=1, le=500)


class StructuredQuery(BaseModel):
    org_id: int = Field(..., ge=1)
    mode: Literal["structured", "raw_cypher"] = "structured"
    filter: StructuredFilter | None = None
    cypher: str | None = None  # required if mode == raw_cypher
    params: dict[str, Any] = Field(default_factory=dict)


def _reject_off_scope_repo_param(
    params: dict[str, Any] | None,
    claims: JWTClaims,
) -> None:
    """Reject ``repo`` / ``repo_name`` params that the JWT cannot read.

    Mirrors the MCP gateway gate: a Brain caller that supplies a
    ``repo`` filter parameter must be entitled to that repo, otherwise
    enforce_repo_scope would silently filter the result to zero — better
    to 403 explicitly so the agent surfaces the auth error.
    """
    if not params:
        return
    from brain_api.governance.rbac import repo_scope_active

    if not repo_scope_active(claims):
        return
    allowed = {str(r).lower() for r in (claims.repo_scopes or [])}
    for key in ("repo", "repo_name", "repo_full_name"):
        value = params.get(key)
        if value is None:
            continue
        if str(value).lower() not in allowed:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"jwt repo_scopes does not permit access to repo {value}",
            )


def _compile_structured(q: StructuredFilter, org_id: int) -> tuple[str, dict[str, Any]]:
    where: list[str] = ["n.org_id = $org_id", "n.superseded_by IS NULL"]
    params: dict[str, Any] = {"org_id": org_id, "limit": q.limit}
    if q.type:
        where.append("n.type = $type")
        params["type"] = q.type.value
    if q.change_id:
        where.append("n.change_id = $change_id")
        params["change_id"] = q.change_id
    if q.source_system:
        where.append("n.source_system = $source_system")
        params["source_system"] = q.source_system
    if q.since_iso:
        where.append("n.event_time >= datetime($since_iso)")
        params["since_iso"] = q.since_iso
    cypher = (
        "MATCH (n:Atom) WHERE "
        + " AND ".join(where)
        + " RETURN n {.*} AS atom ORDER BY n.event_time DESC LIMIT $limit"
    )
    return cypher, params


@router.post("")
async def query(
    body: StructuredQuery,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    org_id = require_org_access(claims, body.org_id)
    require_access(claims, "governance", "read")
    if body.mode == "raw_cypher":
        if claims.role != "admin":
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "raw_cypher requires admin role"
            )
        if not body.cypher:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "raw_cypher mode needs cypher"
            )
        cypher = enforce_org_id(body.cypher)
        params = {**body.params, "org_id": org_id}
    else:
        cypher, params = _compile_structured(body.filter or StructuredFilter(), org_id)
        cypher, scope_params = maybe_enforce_repo_scope(cypher, claims)
        params.update(scope_params)
        cypher, scope_params = maybe_enforce_channel_scope(cypher, claims)
        params.update(scope_params)
        # Guard the structured DSL: a caller can pass an arbitrary ``repo`` or
        # ``repo_name`` parameter through ``StructuredQuery.params`` (e.g. via
        # the brain.query MCP tool). Reject any value not in the allowlist.
        _reject_off_scope_repo_param(body.params, claims)
    client = await neo4j_client()
    rows = await client.run_read(cypher, params, require_org_filter=False)
    items: list[dict[str, Any]] = []
    for r in rows:
        if "atom" in r:
            items.append({"atom": wire_ready_record(r["atom"])})
        else:
            items.append(r)
    return {"items": items, "count": len(items)}
