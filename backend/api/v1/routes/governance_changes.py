"""Governance Change-view proxy routes.

These endpoints sit in front of the Brain change endpoints so the dashboard
can talk to Brain over the platform's own session JWT. The platform mints a
short-lived Brain *service* token internally (see ``brain_bridge.client``),
so the frontend never needs Brain's signing key and Brain's audience is
always honoured.

Public contract (all under ``/v1/governance``):

* ``GET  /v1/governance/changes``                          — paginated list
* ``GET  /v1/governance/changes/recent?limit=N``           — PR picker list
* ``GET  /v1/governance/changes/{change_id}``              — single change
* ``GET  /v1/governance/changes/{change_id}/timeline``     — timeline
* ``GET  /v1/governance/changes/{change_id}/graph?limit=N``— graph payload
* ``GET  /v1/governance/review-queue``                     — review queue

All routes:
  * require an authenticated user with ``governance:read`` permission
  * pass ``org_id`` from the platform JWT (the client never forwards it)
  * never leak Brain stack traces — they return either the Brain payload or
    a small ``{enabled, message}`` envelope mirroring the compliance routes.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status

from database.db import get_db_session
from database.models.organization_models import OrgRepository
from database.models.project_models import Project, project_repositories
from database.repositories.plugin_repo import PluginConfigRepository
from services.rbac import (
    get_current_user,
    require_org_permission,
    require_repo_access,
)

try:
    from services.brain_bridge import (
        fetch_change,
        fetch_change_graph,
        fetch_change_timeline,
        fetch_changes,
        fetch_graph_overview,
        fetch_project_graph,
        fetch_review_queue,
        flags as _brain_flags,
        normalise_change_item,
    )
except Exception:  # pragma: no cover
    _brain_flags = None  # type: ignore[assignment]
    fetch_change = None  # type: ignore[assignment]
    fetch_change_graph = None  # type: ignore[assignment]
    fetch_change_timeline = None  # type: ignore[assignment]
    fetch_changes = None  # type: ignore[assignment]
    fetch_graph_overview = None  # type: ignore[assignment]
    fetch_project_graph = None  # type: ignore[assignment]
    fetch_review_queue = None  # type: ignore[assignment]
    normalise_change_item = None  # type: ignore[assignment]

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/governance")

_governance_read = Depends(require_org_permission("governance", "read"))
_require_repo_access_change = Depends(require_repo_access(change_param="change_id"))


# ── Helpers ─────────────────────────────────────────────────────────


def _require_org_id(
    user: dict = Depends(get_current_user),
) -> int:
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with an organisation",
        )
    return int(org_id)


def _raw_token(user: dict) -> str | None:
    token = user.get("raw_token") or user.get("token") or user.get("access_token")
    return str(token) if token else None


def _cache_short(response: Response) -> None:
    """Same caching contract as the compliance metrics routes."""
    response.headers["Cache-Control"] = "max-age=15, stale-while-revalidate=60"


def _provenance_disabled_payload() -> dict[str, Any]:
    return {
        "enabled": False,
        "message": "Governance change view is not enabled for this environment.",
    }


def _provenance_available() -> bool:
    return (
        _brain_flags is not None
        and _brain_flags.provenance
        and fetch_changes is not None
    )


def _normalise_item(item: dict[str, Any]) -> dict[str, Any]:
    """Project a Brain change atom through the shared bridge normaliser.

    Falls back to a minimal projection if the brain_bridge import failed (so
    the route still returns *something* in degraded environments).
    """
    if normalise_change_item is not None:
        return normalise_change_item(item)
    payload = item.get("payload") or {}
    if isinstance(payload, str):
        import json
        try:
            payload = json.loads(payload)
        except Exception:
            payload = {}
    change_id = item.get("id") or payload.get("change_id") or ""
    return {
        "change_id": change_id,
        "short_id": change_id[-6:] if change_id else "",
        "display_title": payload.get("title") or item.get("title") or "(untitled)",
        "title": payload.get("title") or item.get("title") or "(untitled)",
        "pr_number": payload.get("pr_number"),
        "repo_name": payload.get("repo_name") or payload.get("repo"),
        "branch": payload.get("branch"),
        "status": payload.get("status") or item.get("status"),
        "readiness_band": payload.get("readiness_band"),
        "readiness_score": payload.get("readiness_score"),
        "risk_count": payload.get("risk_count") or 0,
        "decision_count": payload.get("decision_count") or 0,
        "owner": payload.get("primary_owner"),
        "last_event_at": payload.get("last_event_at") or item.get("created_at"),
        "updated_at": payload.get("last_event_at") or item.get("created_at"),
        "url": None,
    }


def _allowed_change_repos(org_id: int) -> set[str]:
    """Return demo/org VCS allowlist for Brain change projection filtering."""
    try:
        with get_db_session() as session:
            rows = PluginConfigRepository(session).list_all_for_org(org_id)
            allowed: set[str] = set()
            for row in rows:
                provider_data = row.provider_data or {}
                for repo in provider_data.get("allowed_repos") or []:
                    if repo:
                        allowed.add(str(repo).lower())
            return allowed
    except Exception:
        _logger.debug("change repo allowlist lookup failed for org_id=%s", org_id, exc_info=True)
        return set()


def _filter_changes_by_allowed_repos(org_id: int, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    allowed = _allowed_change_repos(org_id)
    if not allowed:
        return items
    filtered: list[dict[str, Any]] = []
    for item in items:
        repo = str(item.get("repo_name") or item.get("repository") or "").lower()
        if repo and repo in allowed:
            filtered.append(item)
    return filtered


# Back-compat alias — kept so existing tests that monkeypatch this symbol
# (test_governance_changes_routes::test_recent_changes_*) continue to work.
def _reduce_recent(item: dict[str, Any]) -> dict[str, Any]:
    """Deprecated: use :func:`_normalise_item`. Kept for test back-compat.

    Returns the legacy 5-field PR-picker projection. New callers should
    prefer the richer ``_normalise_item`` shape exposed via the routes
    themselves.
    """
    normalised = _normalise_item(item)
    return {
        "change_id": normalised["change_id"],
        "title": normalised["display_title"],
        "pr_number": normalised["pr_number"],
        "repo_name": normalised["repo_name"],
        "status": normalised["status"],
        "updated_at": normalised["last_event_at"],
    }


def _timeline_payload_is_usable(payload: dict[str, Any] | None) -> bool:
    """Return true when Brain assembler returned the shape ChangeView renders."""
    if not isinstance(payload, dict):
        return False
    extras = payload.get("extras")
    if isinstance(extras, dict) and isinstance(extras.get("change"), dict):
        return True
    return isinstance(payload.get("change"), dict) or isinstance(payload.get("timeline"), list)


async def _fallback_change_timeline(
    *,
    org_id: int,
    change_id: str,
    user: dict,
) -> dict[str, Any] | None:
    """Build a ChangeView-compatible timeline from the graph when assembler fails.

    The Brain change timeline normally comes from the assembler's `change_view`
    strategy. Demo and cold-start environments can still have complete graph
    evidence while the assembler returns an error, so we synthesize the minimal
    shape the UI needs from `/changes/{id}` and `/changes/{id}/graph`.
    """
    if fetch_change is None or fetch_change_graph is None:
        return None
    change = await fetch_change(org_id=org_id, change_id=change_id, jwt=user)
    if not isinstance(change, dict):
        return None
    graph = await fetch_change_graph(org_id=org_id, change_id=change_id, limit=80, jwt=user)
    nodes = graph.get("nodes") if isinstance(graph, dict) else []
    timeline: list[dict[str, Any]] = []
    if isinstance(nodes, list):
        for node in nodes:
            if not isinstance(node, dict) or node.get("id") == change_id:
                continue
            event_type = node.get("type") or "atom"
            timeline.append(
                {
                    "id": node.get("id"),
                    "atom_id": node.get("id"),
                    "type": event_type,
                    "summary": node.get("summary") or node.get("id"),
                    "display": {
                        "headline": node.get("summary") or node.get("id"),
                        "title": node.get("summary") or node.get("id"),
                    },
                }
            )
    return {
        "strategy": "change_view",
        "items": timeline,
        "extras": {
            "change": change,
            "timeline": timeline,
            "timeline_fallback": True,
        },
    }


# ── Routes ──────────────────────────────────────────────────────────


@router.get(
    "/changes",
    response_model=dict,
    summary="List governance Changes (proxy to Brain).",
)
async def list_governance_changes(
    response: Response,
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_governance_read,
) -> dict[str, Any]:
    _cache_short(response)
    if not _provenance_available():
        return _provenance_disabled_payload()
    result = await fetch_changes(
        org_id=org_id,
        status=status_filter,
        limit=limit,
        jwt=user,
    )
    if result is None:
        return _provenance_disabled_payload()
    raw_items = result.get("items") or []
    if offset:
        raw_items = raw_items[offset:]
    items = _filter_changes_by_allowed_repos(org_id, [_normalise_item(item) for item in raw_items])
    return {
        "enabled": True,
        "items": items,
        "count": len(items),
        "next_cursor": result.get("next_cursor"),
    }


@router.get(
    "/changes/recent",
    response_model=dict,
    summary="Recent Changes reduced for the PR picker.",
)
async def list_recent_changes(
    response: Response,
    limit: int = Query(20, ge=1, le=100),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_governance_read,
) -> dict[str, Any]:
    _cache_short(response)
    if not _provenance_available():
        return _provenance_disabled_payload()
    result = await fetch_changes(
        org_id=org_id,
        status=None,
        limit=limit,
        jwt=user,
    )
    if result is None:
        return _provenance_disabled_payload()
    raw_items = result.get("items") or []
    reduced = _filter_changes_by_allowed_repos(org_id, [_normalise_item(item) for item in raw_items])
    return {
        "enabled": True,
        "items": reduced,
        "count": len(reduced),
    }


@router.get(
    "/changes/graph/overview",
    response_model=dict,
    summary="Org-level Brain graph overview.",
)
async def get_governance_graph_overview(
    response: Response,
    limit: int = Query(120, ge=1, le=300),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_governance_read,
) -> dict[str, Any]:
    _cache_short(response)
    if not _provenance_available() or fetch_graph_overview is None:
        return _provenance_disabled_payload()
    result = await fetch_graph_overview(
        org_id=org_id,
        limit=limit,
        jwt=user,
    )
    if result is None:
        return _provenance_disabled_payload()
    return {"enabled": True, **result}


@router.get(
    "/changes/{change_id}",
    response_model=dict,
    summary="Single Change with denormalized counters.",
)
async def get_governance_change(
    response: Response,
    change_id: str = Path(..., min_length=1),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_governance_read,
    _repo=_require_repo_access_change,
) -> dict[str, Any]:
    _cache_short(response)
    if not _provenance_available() or fetch_change is None:
        return _provenance_disabled_payload()
    result = await fetch_change(
        org_id=org_id,
        change_id=change_id,
        jwt=user,
    )
    if result is None:
        return _provenance_disabled_payload()
    return {"enabled": True, **result}


@router.get(
    "/changes/{change_id}/timeline",
    response_model=dict,
    summary="Timeline events for a Change.",
)
async def get_governance_change_timeline(
    response: Response,
    change_id: str = Path(..., min_length=1),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_governance_read,
    _repo=_require_repo_access_change,
) -> dict[str, Any]:
    _cache_short(response)
    if not _provenance_available() or fetch_change_timeline is None:
        return _provenance_disabled_payload()
    result = await fetch_change_timeline(
        org_id=org_id,
        change_id=change_id,
        jwt=user,
    )
    if not _timeline_payload_is_usable(result):
        fallback = await _fallback_change_timeline(
            org_id=org_id,
            change_id=change_id,
            user=user,
        )
        if fallback is not None:
            return {"enabled": True, **fallback}
    if result is None:
        return _provenance_disabled_payload()
    return {"enabled": True, **result}


@router.get(
    "/changes/{change_id}/graph",
    response_model=dict,
    summary="Graph payload (nodes + edges) for a Change.",
)
async def get_governance_change_graph(
    response: Response,
    change_id: str = Path(..., min_length=1),
    limit: int = Query(120, ge=1, le=300),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_governance_read,
    _repo=_require_repo_access_change,
) -> dict[str, Any]:
    _cache_short(response)
    if not _provenance_available() or fetch_change_graph is None:
        return _provenance_disabled_payload()
    result = await fetch_change_graph(
        org_id=org_id,
        change_id=change_id,
        limit=limit,
        jwt=user,
    )
    if result is None:
        return _provenance_disabled_payload()
    return {"enabled": True, **result}


@router.get(
    "/projects/{project_id}/graph",
    response_model=dict,
    summary="Project-scoped graph payload (nodes + edges).",
)
async def get_governance_project_graph(
    response: Response,
    project_id: int = Path(..., ge=1),
    limit: int = Query(300, ge=1, le=500),
    atom_type: str | None = Query(None),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_governance_read,
) -> dict[str, Any]:
    """Resolve platform project repos, then ask Brain for the repo-scoped graph."""
    _cache_short(response)
    if not _provenance_available() or fetch_project_graph is None:
        return _provenance_disabled_payload()

    with get_db_session() as db:
        project = (
            db.query(Project)
            .filter(
                Project.id == project_id,
                Project.org_id == org_id,
                Project.status != "deleted",
            )
            .first()
        )
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        repos = (
            db.query(OrgRepository)
            .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
            .filter(project_repositories.c.project_id == project.id)
            .all()
        )
        repo_names = sorted({str(repo.full_name) for repo in repos if repo.full_name})
        project_payload = {
            "id": project.id,
            "name": project.name,
            "slug": project.slug,
            "repo_count": len(repo_names),
            "repos": repo_names,
        }

    if not repo_names:
        return {
            "enabled": True,
            "project": project_payload,
            "project_id": project_id,
            "nodes": [],
            "edges": [],
        }

    result = await fetch_project_graph(
        org_id=org_id,
        project_id=project_id,
        repos=repo_names,
        limit=limit,
        atom_type=atom_type,
        jwt=user,
    )
    if result is None:
        return _provenance_disabled_payload()
    return {"enabled": True, "project": project_payload, **result}


@router.get(
    "/changes/{change_id}/readiness-gate",
    response_model=dict,
    summary="Consolidated release-readiness verdict (plan §4.2).",
)
async def get_governance_change_readiness_gate(
    response: Response,
    change_id: str = Path(..., min_length=1),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_governance_read,
    _repo_ctx=_require_repo_access_change,
) -> dict[str, Any]:
    """Evaluate the 7 NEW release-readiness gates (plan §4.2 #2).

    Pulls the typed BrainContextBundle that ``change_view`` emits under
    ``extras.bundle`` and consults the operating/business/compliance
    slices to evaluate each gate. The legacy 4-component readiness
    score (plan_checks 40%, risk 25%, human_review 20%, precedent 15%)
    is included as ``components`` so the page can render the existing
    bar alongside the new gate table.
    """
    from services.governance.readiness_gate import evaluate_readiness_gate

    _cache_short(response)
    if not _provenance_available() or fetch_change_timeline is None or fetch_change is None:
        return _provenance_disabled_payload()

    timeline = await fetch_change_timeline(
        org_id=org_id,
        change_id=change_id,
        jwt=user,
    )
    change = await fetch_change(
        org_id=org_id,
        change_id=change_id,
        jwt=user,
    )
    if timeline is None and change is None:
        return _provenance_disabled_payload()
    extras = (timeline or {}).get("extras") or {}
    bundle_envelope = extras.get("bundle") or {}
    readiness_extras = extras.get("readiness") or {}
    verdict = evaluate_readiness_gate(
        org_id=org_id,
        change_id=change_id,
        change=change or (timeline or {}).get("change"),
        bundle_envelope=bundle_envelope,
        readiness_extras=readiness_extras,
    )
    return verdict


@router.get(
    "/review-queue",
    response_model=dict,
    summary="Review queue items (pending governance decisions).",
)
async def get_governance_review_queue(
    response: Response,
    status_filter: str | None = Query("pending", alias="status"),
    limit: int = Query(100, ge=1, le=500),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_governance_read,
) -> dict[str, Any]:
    _cache_short(response)
    if not _provenance_available() or fetch_review_queue is None:
        return _provenance_disabled_payload()
    result = await fetch_review_queue(
        org_id=org_id,
        status=status_filter,
        limit=limit,
        jwt=user,
    )
    if result is None:
        return _provenance_disabled_payload()
    return {"enabled": True, **result}
