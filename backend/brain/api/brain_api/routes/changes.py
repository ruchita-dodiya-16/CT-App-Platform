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

from brain_api.dependencies.auth import (
    JWTClaims,
    get_jwt_claims,
    require_access,
    require_org_access,
    require_repo_access,
)
from brain_api.config import get_settings
from brain_api.governance.rbac import maybe_enforce_channel_scope, maybe_enforce_repo_scope
from brain_api.graph_payload import wire_ready_record
from brain_api.neo4j_client import neo4j_client
from brain_api.services.prs_v1_shim import list_changes_service
from brain_api.view_model import attach_display, attach_timeline_display

router = APIRouter(prefix="/changes", tags=["changes"])


@router.get("")
async def list_changes(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    project_id: Annotated[str | None, Query()] = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    owner: Annotated[str | None, Query()] = None,
    band: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    if project_id is not None:
        result = await list_changes_service(
            claims=claims,
            project_id=project_id,
            status_filter=status_filter,  # type: ignore[arg-type]
            band=band,  # type: ignore[arg-type]
            limit=limit,
            cursor=cursor,
        )
        return result.model_dump(mode="json")
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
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
        "MATCH (c:ChangeAtom) WHERE " + " AND ".join(where) + " RETURN c {.*} AS change ORDER BY c.id DESC LIMIT $limit"
    )
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims, node_alias="c")
    params.update(scope_params)
    client = await neo4j_client()
    rows = await client.run_read(cypher, params, require_org_filter=False)
    items = [attach_display(wire_ready_record(r["change"])) for r in rows]
    next_cursor = items[-1]["id"] if len(items) == limit else None
    return {"items": items, "next_cursor": next_cursor, "count": len(items)}


@router.get("/by-pr")
async def get_change_by_pr(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    repo: Annotated[str, Query(min_length=1, description="GitHub owner/repo or full slug")],
    pr: Annotated[int, Query(ge=1, description="Pull request number")],
) -> dict[str, Any]:
    """Lookup a ChangeAtom by its originating (repo, pr_number).

    Lets MCP tools and the UI accept human references like ``jimil-ct/Test-repo``
    + PR #3 instead of the opaque ``chg_…`` identifier. Returns the same shape
    as ``GET /v1/changes/{id}``, with the additive ``display`` block populated.
    """
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    # Per-PR lookup explicitly passes a repo string — gate it before we hit
    # the graph so cross-repo probes 403 instead of returning an empty list.
    require_repo_access(claims, repo)
    client = await neo4j_client()
    # ChangeAtoms do not always carry repo/pr at the node level — the
    # originating Decision atom does (top-level ``repo`` + ``payload.pr_number``).
    # We resolve the change_id via the decision then read the canonical Change.
    dec_rows = await client.run_read(
        """
        MATCH (d:Atom)
        WHERE d.org_id = $org_id
          AND d.type = 'decision'
          AND coalesce(d.superseded_by, '') = ''
          AND d.repo = $repo
          AND d.payload CONTAINS $pr_marker
          AND d.change_id IS NOT NULL
        RETURN d.change_id AS change_id LIMIT 1
        """,
        {
            "org_id": org_id,
            "repo": repo,
            "pr_marker": f'"pr_number": {pr}',
        },
    )
    cid: str | None = dec_rows[0].get("change_id") if dec_rows else None
    if not cid:
        # JSON formatting fallback — some payloads use compact JSON.
        dec_rows = await client.run_read(
            """
            MATCH (d:Atom)
            WHERE d.org_id = $org_id
              AND d.type = 'decision'
              AND coalesce(d.superseded_by, '') = ''
              AND d.repo = $repo
              AND d.payload CONTAINS $pr_marker
              AND d.change_id IS NOT NULL
            RETURN d.change_id AS change_id LIMIT 1
            """,
            {
                "org_id": org_id,
                "repo": repo,
                "pr_marker": f'"pr_number":{pr}',
            },
        )
        cid = dec_rows[0].get("change_id") if dec_rows else None
    if not cid:
        raise HTTPException(404, f"no change found for repo={repo} pr={pr}")
    rows = await client.run_read(
        "MATCH (c:ChangeAtom {id:$id}) WHERE c.org_id=$org_id RETURN c {.*} AS change LIMIT 1",
        {"id": cid, "org_id": org_id},
    )
    if not rows:
        # Fallback: the decision's stamped change_id may not match the canonical
        # ChangeAtom id because change_correlator can mint its own ULID when the
        # source event's change_id doesn't follow the expected format (or for
        # legacy/synthetic events). In that case we look up the decision once
        # more to get its title + actor + timestamp, and find a ChangeAtom that
        # the correlator produced for the same logical change (same title and
        # owner, minted around the same time).
        title_rows = await client.run_read(
            """
            MATCH (d:Atom)
            WHERE d.org_id = $org_id
              AND d.type = 'decision'
              AND coalesce(d.superseded_by, '') = ''
              AND d.repo = $repo
              AND (d.payload CONTAINS $pr_marker_a OR d.payload CONTAINS $pr_marker_b)
            RETURN d.payload AS payload, d.event_time AS event_time LIMIT 1
            """,
            {
                "org_id": org_id,
                "repo": repo,
                "pr_marker_a": f'"pr_number": {pr}',
                "pr_marker_b": f'"pr_number":{pr}',
            },
        )
        if title_rows:
            import json as _json
            try:
                dec_payload = _json.loads(title_rows[0].get("payload") or "{}")
            except Exception:
                dec_payload = {}
            dec_title = (dec_payload.get("title") or "").strip()
            if dec_title:
                # Match by exact title — ChangeAtom payload is JSON-encoded too.
                title_marker = f'"title": "{dec_title}"'
                match_rows = await client.run_read(
                    """
                    MATCH (c:ChangeAtom)
                    WHERE c.org_id = $org_id
                      AND coalesce(c.superseded_by, '') = ''
                      AND c.payload CONTAINS $title_marker
                    RETURN c {.*} AS change
                    ORDER BY c.ingest_time DESC LIMIT 1
                    """,
                    {"org_id": org_id, "title_marker": title_marker},
                )
                if match_rows:
                    rows = match_rows
    if not rows:
        raise HTTPException(404, f"change for repo={repo} pr={pr} not found")
    record = wire_ready_record(rows[0]["change"])
    payload = record.get("payload")
    if isinstance(payload, dict):
        # Hoist resolved repo/pr into the change payload so the projector
        # produces a "PR #N · repo" headline even though the change atom
        # itself doesn't carry these fields.
        payload.setdefault("pr_number", pr)
        payload.setdefault("repo_name", repo)
    return attach_display(record)


@router.get("/graph/overview")
async def get_graph_overview(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    limit: Annotated[int, Query(ge=1, le=300)] = 120,
) -> dict[str, Any]:
    """Org-level graph overview for graph explorer landing state."""
    org_id = require_org_access(claims, claims.org_id)
    client = await neo4j_client()
    rel_rows = await client.run_read(
        """
        MATCH (a:Atom)-[r]->(b:Atom)
        WHERE (a.org_id = $org_id OR a.org_id = 0)
          AND (b.org_id = $org_id OR b.org_id = 0)
          AND a.superseded_by IS NULL
          AND b.superseded_by IS NULL
        RETURN a {.*} AS src_atom,
               b {.*} AS dst_atom,
               type(r) AS rel_type,
               startNode(r).id AS sid,
               endNode(r).id AS eid
        LIMIT $limit
        """,
        {"org_id": org_id, "limit": limit},
    )
    atom_rows = await client.run_read(
        """
        MATCH (n:Atom)
        WHERE n.org_id = $org_id AND n.superseded_by IS NULL
        RETURN n {.*} AS atom
        ORDER BY coalesce(n.event_time, n.created_at, '') DESC, n.id DESC
        LIMIT $limit
        """,
        {"org_id": org_id, "limit": limit},
    )

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def _add_node(atom: dict[str, Any] | None) -> None:
        if not atom:
            return
        a = wire_ready_record(atom)
        aid = str(a.get("id") or "")
        if not aid:
            return
        nodes[aid] = {
            "id": aid,
            "type": a.get("type"),
            "summary": a.get("summary") or a.get("title") or a.get("path") or aid,
        }

    def _edge(src: str, dst: str, rel_type: str) -> None:
        key = (src, dst, rel_type)
        if key not in seen:
            seen.add(key)
            edges.append({"src": src, "dst": dst, "type": rel_type})

    for row in rel_rows:
        _add_node(row.get("src_atom"))
        _add_node(row.get("dst_atom"))
        sid = row.get("sid")
        eid = row.get("eid")
        if sid is not None and eid is not None:
            _edge(str(sid), str(eid), str(row.get("rel_type") or ""))

    for row in atom_rows:
        _add_node(row.get("atom"))

    return {"nodes": list(nodes.values()), "edges": edges}


@router.get("/{change_id}/graph")
async def get_change_graph(
    change_id: Annotated[str, Path(min_length=1)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    limit: Annotated[int, Query(ge=1, le=300)] = 120,
) -> dict[str, Any]:
    """Neighborhood of a Change for graph UIs (nodes + directed-ish edges)."""
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    client = await neo4j_client()
    cypher = """
        MATCH (c:ChangeAtom {id: $cid})
        WHERE c.org_id = $org_id
        RETURN c {.*} AS change
        LIMIT 1
        """
    params = {"cid": change_id, "org_id": org_id}
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims, node_alias="c")
    params.update(scope_params)
    crow = await client.run_read(
        cypher,
        params,
        require_org_filter=False,
    )
    if not crow:
        raise HTTPException(404, "change not found")
    cypher = """
        MATCH (c:ChangeAtom {id: $cid})-[r]-(n:Atom)
        WHERE c.org_id = $org_id AND n.org_id = $org_id AND n.superseded_by IS NULL
        RETURN n {.*} AS atom, type(r) AS rel_type,
               startNode(r).id AS sid, endNode(r).id AS eid
        LIMIT $limit
        """
    params = {"cid": change_id, "org_id": org_id, "limit": limit}
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims, node_alias="n")
    params.update(scope_params)
    cypher, scope_params = maybe_enforce_channel_scope(cypher, claims, node_alias="n")
    params.update(scope_params)
    rows = await client.run_read(cypher, params, require_org_filter=False)
    cypher = """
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
        """
    params = {"cid": change_id, "org_id": org_id, "limit": limit}
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims, node_alias="n")
    params.update(scope_params)
    cypher, scope_params = maybe_enforce_channel_scope(cypher, claims, node_alias="n")
    params.update(scope_params)
    context_rows = await client.run_read(cypher, params, require_org_filter=False)
    # Atoms often share `change_id` before explicit linker relationships exist.
    cypher = """
        MATCH (n:Atom)
        WHERE n.org_id = $org_id AND n.superseded_by IS NULL
          AND n.change_id = $chgid AND n.id <> $chgid
        RETURN n {.*} AS atom
        LIMIT $limit
        """
    params = {"org_id": org_id, "chgid": change_id, "limit": limit}
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims, node_alias="n")
    params.update(scope_params)
    cypher, scope_params = maybe_enforce_channel_scope(cypher, claims, node_alias="n")
    params.update(scope_params)
    cohort_rows = await client.run_read(cypher, params, require_org_filter=False)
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
    require_access(claims, "governance", "read")
    client = await neo4j_client()
    cypher = """
        MATCH (c:ChangeAtom {id: $id})
        WHERE c.org_id = $org_id
        RETURN c {.*} AS change
        LIMIT 1
        """
    params = {"id": change_id, "org_id": org_id}
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims, node_alias="c")
    params.update(scope_params)
    rows = await client.run_read(cypher, params, require_org_filter=False)
    if not rows:
        raise HTTPException(404, "change not found")
    return attach_display(wire_ready_record(rows[0]["change"]))


@router.get("/{change_id}/timeline")
async def get_change_timeline(
    change_id: Annotated[str, Path(min_length=1)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    max_staleness_s: Annotated[int | None, Query(ge=0)] = None,
) -> dict[str, Any]:
    """Delegates to assembler `change_view` strategy. Cached p95 <250ms."""
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    settings = get_settings()
    payload: dict[str, Any] = {
        "org_id": org_id,
        "strategy": "change_view",
        "actor": claims.sub,
        "inputs": {"change_id": change_id, "max_staleness_s": max_staleness_s},
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as http:
            resp = await http.post(
                f"{settings.BRAIN_ASSEMBLER_URL}/assemble", json=payload
            )
            resp.raise_for_status()
            body = resp.json()
    except httpx.TimeoutException:
        raise HTTPException(504, "assembler timeout") from None

    # Attach the user-facing ``display`` block additively. Existing keys are
    # preserved so the dashboard's current rendering path keeps working.
    extras = body.get("extras") or {}
    change = extras.get("change")
    if isinstance(change, dict):
        attach_display(change)
    items = body.get("items")
    if isinstance(items, list):
        for it in items:
            if isinstance(it, dict):
                attach_timeline_display(it)
    timeline = extras.get("timeline")
    if isinstance(timeline, list):
        for it in timeline:
            if isinstance(it, dict):
                attach_timeline_display(it)
    return body
