"""Project-scoped graph endpoints.

Brain does not own Platform projects. The platform resolves a project to its
repositories, then calls this route with that repo allowlist.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_access, require_org_access
from brain_api.governance.rbac import require_repo_access
from brain_api.graph_payload import wire_ready_record
from brain_api.neo4j_client import neo4j_client

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("/graph")
async def get_project_graph(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    repo: Annotated[list[str], Query(min_length=1)],
    limit: Annotated[int, Query(ge=1, le=500)] = 300,
    atom_type: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    """Return a repo-scoped graph for a platform project."""
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    repos = sorted({str(r).strip() for r in repo if str(r).strip()})
    for repo_name in repos:
        require_repo_access(claims, repo_name)

    if not repos:
        return {"nodes": [], "edges": []}

    client = await neo4j_client()
    rows = await client.run_read(
        """
        MATCH (n)
        WHERE (n:Atom OR n:ChangeAtom)
          AND n.org_id = $org_id
          AND coalesce(n.superseded_by, '') = ''
          AND (
            n.repo IN $repos
            OR n.repo_name IN $repos
            OR n.repo_full_name IN $repos
          )
          AND ($atom_type IS NULL OR n.type = $atom_type)
        WITH n ORDER BY coalesce(n.event_time, n.ingest_time) DESC LIMIT $limit
        OPTIONAL MATCH (n)-[r]-(m)
        WHERE (m:Atom OR m:ChangeAtom)
          AND (m.org_id = $org_id OR m.org_id = 0)
          AND coalesce(m.superseded_by, '') = ''
        RETURN n {.*} AS seed,
               m {.*} AS neighbor,
               type(r) AS rel_type,
               startNode(r).id AS sid,
               endNode(r).id AS eid
        """,
        {
            "org_id": org_id,
            "repos": repos,
            "limit": limit,
            "atom_type": atom_type,
        },
        require_org_filter=False,
    )

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str]] = set()

    def add_node(raw: Any) -> None:
        if not raw:
            return
        record = wire_ready_record(raw)
        node_id = str(record.get("id") or "")
        if not node_id:
            return
        nodes[node_id] = {
            "id": node_id,
            "type": record.get("type"),
            "summary": record.get("summary") or record.get("title") or node_id,
            "repo": record.get("repo") or record.get("repo_name") or record.get("repo_full_name"),
        }

    def add_edge(src: Any, dst: Any, rel_type: Any) -> None:
        if src is None or dst is None:
            return
        edge = (str(src), str(dst), str(rel_type or "RELATED"))
        if edge in seen_edges:
            return
        seen_edges.add(edge)
        edges.append({"src": edge[0], "dst": edge[1], "type": edge[2]})

    for row in rows:
        add_node(row.get("seed"))
        add_node(row.get("neighbor"))
        add_edge(row.get("sid"), row.get("eid"), row.get("rel_type"))

    return {"nodes": list(nodes.values()), "edges": edges}
