"""Change-first endpoints — V1's primary surface (ADR-013).

GET /changes                — paginated list
GET /changes/{id}           — single Change atom + denormalized counts +
                              readiness fields (addendum §2.3 #5)
GET /changes/{id}/timeline  — full timeline, served from cache when warm
"""

from __future__ import annotations

from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_org_access
from brain_api.config import get_settings
from brain_api.graph_payload import wire_ready_record
from brain_api.neo4j_client import neo4j_client

router = APIRouter(prefix="/changes", tags=["changes"])


@router.get("")
async def list_changes(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    owner: Annotated[str | None, Query()] = None,
    band: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    org_id = require_org_access(claims, claims.org_id)
    where = ["c.org_id = $org_id", "c.superseded_by IS NULL"]
    params: dict[str, Any] = {"org_id": org_id, "limit": limit}
    if status_filter:
        where.append("coalesce(c.status, 'intent') = $status")
        params["status"] = status_filter
    if owner:
        where.append("c.primary_owner = $owner")
        params["owner"] = owner
    if band:
        where.append("c.readiness_band = $band")
        params["band"] = band
    if cursor:
        where.append("c.id < $cursor")
        params["cursor"] = cursor
    cypher = (
        "MATCH (c:ChangeAtom) WHERE "
        + " AND ".join(where)
        + " RETURN c {.*} AS change ORDER BY c.id DESC LIMIT $limit"
    )
    client = await neo4j_client()
    rows = await client.run_read(cypher, params, require_org_filter=False)
    items = [wire_ready_record(r["change"]) for r in rows]
    next_cursor = items[-1]["id"] if len(items) == limit else None
    return {"items": items, "next_cursor": next_cursor, "count": len(items)}


@router.get("/{change_id}/graph")
async def get_change_graph(
    change_id: Annotated[str, Path(min_length=1)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    limit: Annotated[int, Query(ge=1, le=300)] = 120,
) -> dict[str, Any]:
    """Neighborhood of a Change for graph UIs (nodes + directed-ish edges)."""
    org_id = require_org_access(claims, claims.org_id)
    client = await neo4j_client()
    crow = await client.run_read(
        """
        MATCH (c:ChangeAtom {id: $cid})
        WHERE c.org_id = $org_id
        RETURN c {.*} AS change
        LIMIT 1
        """,
        {"cid": change_id, "org_id": org_id},
    )
    if not crow:
        raise HTTPException(404, "change not found")
    rows = await client.run_read(
        """
        MATCH (c:ChangeAtom {id: $cid})-[r]-(n:Atom)
        WHERE c.org_id = $org_id AND n.org_id = $org_id AND n.superseded_by IS NULL
        RETURN n {.*} AS atom, type(r) AS rel_type,
               startNode(r).id AS sid, endNode(r).id AS eid
        LIMIT $limit
        """,
        {"cid": change_id, "org_id": org_id, "limit": limit},
    )
    context_rows = await client.run_read(
        """
        MATCH (c:ChangeAtom {id: $cid})-[r1]-(n:Atom)-[r2]-(m:Atom)
        WHERE c.org_id = $org_id
          AND n.org_id = $org_id
          AND (m.org_id = $org_id OR m.org_id = 0)
          AND n.superseded_by IS NULL
          AND m.superseded_by IS NULL
          AND m.id <> c.id
          AND type(r1) IN [
            'HAS_DISCUSSION',
            'HAS_DECISION',
            'HAS_PLAN_CHECK',
            'HAS_REVIEW',
            'HAS_VERIFICATION',
            'PRODUCED_OUTPUT'
          ]
          AND type(r2) IN [
            'HAS_DISCUSSION',
            'HAS_DECISION',
            'HAS_REVIEW',
            'HAS_VERIFICATION',
            'CONSUMED_CONTEXT',
            'APPLIED_POLICY',
            'CITES_POLICY',
            'CITES_RISK',
            'PRODUCED_BY_AGENT',
            'HAS_EXTERNAL_CONTEXT',
            'MAPS_TO',
            'RELATED_INTEL',
            'TRIGGERED_BY'
          ]
          AND m.type IN [
            'change',
            'decision',
            'discussion',
            'policy',
            'provenance',
            'review',
            'verification',
            'agent',
            'threat',
            'external_intel',
            'known_exploited',
            'exploitability',
            'cwe',
            'mitre_technique',
            'mitre_capec',
            'adversarial_ai',
            'defensive_technique',
            'compliance_framework'
          ]
        RETURN n {.*} AS via_atom,
               m {.*} AS atom,
               type(r1) AS via_rel_type,
               startNode(r1).id AS via_sid,
               endNode(r1).id AS via_eid,
               type(r2) AS rel_type,
               startNode(r2).id AS sid,
               endNode(r2).id AS eid
        LIMIT $limit
        """,
        {"cid": change_id, "org_id": org_id, "limit": limit},
    )
    # Atoms often share `change_id` before explicit linker relationships exist.
    cohort_rows = await client.run_read(
        """
        MATCH (n:Atom)
        WHERE n.org_id = $org_id AND n.superseded_by IS NULL
          AND n.change_id = $chgid AND n.id <> $chgid
        RETURN n {.*} AS atom
        LIMIT $limit
        """,
        {"org_id": org_id, "chgid": change_id, "limit": limit},
    )
    center = wire_ready_record(crow[0]["change"])
    cid = str(center.get("id") or change_id)
    nodes: dict[str, dict[str, Any]] = {
        cid: {
            "id": cid,
            "type": center.get("type"),
            "summary": center.get("summary") or center.get("title") or cid,
        }
    }
    edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def _edge(src: str, dst: str, rel_type: str) -> None:
        key = (src, dst, rel_type)
        if key not in seen:
            seen.add(key)
            edges.append({"src": src, "dst": dst, "type": rel_type})

    for row in rows:
        atom = row.get("atom")
        if not atom:
            continue
        a = wire_ready_record(atom)
        aid = str(a.get("id") or "")
        if not aid:
            continue
        nodes[aid] = {
            "id": aid,
            "type": a.get("type"),
            "summary": a.get("summary") or a.get("title") or aid,
        }
        rt = str(row.get("rel_type") or "")
        sid = row.get("sid")
        eid = row.get("eid")
        if sid is not None and eid is not None:
            _edge(str(sid), str(eid), rt)

    for row in context_rows:
        for key in ("via_atom", "atom"):
            atom = row.get(key)
            if not atom:
                continue
            a = wire_ready_record(atom)
            aid = str(a.get("id") or "")
            if not aid:
                continue
            nodes[aid] = {
                "id": aid,
                "type": a.get("type"),
                "summary": a.get("summary") or a.get("title") or aid,
            }
        via_sid = row.get("via_sid")
        via_eid = row.get("via_eid")
        if via_sid is not None and via_eid is not None:
            _edge(str(via_sid), str(via_eid), str(row.get("via_rel_type") or ""))
        sid = row.get("sid")
        eid = row.get("eid")
        if sid is not None and eid is not None:
            _edge(str(sid), str(eid), str(row.get("rel_type") or ""))

    for row in cohort_rows:
        atom = row.get("atom")
        if not atom:
            continue
        a = wire_ready_record(atom)
        aid = str(a.get("id") or "")
        if not aid or aid == cid:
            continue
        nodes[aid] = {
            "id": aid,
            "type": a.get("type"),
            "summary": a.get("summary") or a.get("title") or aid,
        }
        _edge(cid, aid, "CHANGE_SCOPE")
    return {"change_id": change_id, "nodes": list(nodes.values()), "edges": edges}


@router.get("/{change_id}")
async def get_change(
    change_id: Annotated[str, Path(min_length=1)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    org_id = require_org_access(claims, claims.org_id)
    client = await neo4j_client()
    rows = await client.run_read(
        """
        MATCH (c:ChangeAtom {id: $id})
        WHERE c.org_id = $org_id
        RETURN c {.*} AS change
        LIMIT 1
        """,
        {"id": change_id, "org_id": org_id},
    )
    if not rows:
        raise HTTPException(404, "change not found")
    return wire_ready_record(rows[0]["change"])


@router.get("/{change_id}/timeline")
async def get_change_timeline(
    change_id: Annotated[str, Path(min_length=1)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    max_staleness_s: Annotated[int | None, Query(ge=0)] = None,
) -> dict[str, Any]:
    """Delegates to assembler `change_view` strategy. Cached p95 <250ms."""
    org_id = require_org_access(claims, claims.org_id)
    settings = get_settings()
    payload: dict[str, Any] = {
        "org_id": org_id,
        "strategy": "change_view",
        "actor": claims.sub,
        "inputs": {"change_id": change_id, "max_staleness_s": max_staleness_s},
    }
    try:
        async with httpx.AsyncClient(timeout=2.0) as http:
            resp = await http.post(
                f"{settings.BRAIN_ASSEMBLER_URL}/assemble", json=payload
            )
            resp.raise_for_status()
            return resp.json()
    except httpx.TimeoutException:
        raise HTTPException(504, "assembler timeout") from None
