"""Higher-level integration helpers — IDE guidance, verify, PR review, Phase 3."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Mapping

from services.brain_bridge.client import (
    BrainAccessContext,
    bridge_brain_api,
)
from services.brain_bridge.flags import flags


def _brain_context(
    org_id: int | None,
    user_or_context: Any,
    *,
    repo_scopes: list[str] | None = None,
    repo_access_mode: str | None = None,
) -> BrainAccessContext | None:
    """Build the signed Brain AccessContext from the platform user context."""
    if isinstance(user_or_context, BrainAccessContext):
        ctx = user_or_context
    elif isinstance(user_or_context, Mapping):
        ctx = BrainAccessContext.for_user(user_or_context)
    elif user_or_context is None and org_id is not None:
        ctx = BrainAccessContext.system(int(org_id))
    else:
        return None
    if repo_scopes is None and repo_access_mode is None:
        return ctx
    allowed_scopes = [str(r) for r in (repo_scopes or ctx.repo_scopes)]
    if ctx.repo_access_mode == "allowlist" and repo_scopes is not None:
        allowed = {str(r).lower() for r in ctx.repo_scopes}
        allowed_scopes = [r for r in allowed_scopes if r.lower() in allowed]
    return BrainAccessContext(
        org_id=ctx.org_id,
        user_id=ctx.user_id,
        role=ctx.role,
        org_role=ctx.org_role,
        repo_scopes=allowed_scopes,
        repo_access_mode=repo_access_mode or ctx.repo_access_mode,
        channel_scopes=list(ctx.channel_scopes),
        channel_access_mode=ctx.channel_access_mode,
        permissions=dict(ctx.permissions),
    )


log = logging.getLogger(__name__)


async def _safe_request(coro: Any, *, timeout_s: float, label: str) -> Any | None:
    try:
        return await asyncio.wait_for(coro, timeout=timeout_s)
    except (asyncio.TimeoutError, Exception) as exc:
        log.info(
            "brain_bridge.fallback",
            extra={"label": label, "err": type(exc).__name__},
        )
        return None


def _is_brain_error(payload: Any) -> bool:
    """Detect the disambiguated 4xx envelope from ``BrainBridgeClient.get``."""
    return isinstance(payload, dict) and payload.get("_brain_error") is True


async def enrich_governance_response(
    *,
    org_id: int,
    change_id: str | None,
    files: list[str] | None,
    query: str | None,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """Hard 500ms budget. Returns assembler bundle or None."""
    if not flags.ide_guidance:
        return None
    client = bridge_brain_api()
    return await _safe_request(
        client.post(
            "/v1/context",
            {
                "strategy": "ide_guidance",
                "org_id": org_id,
                "change_id": change_id,
                "files": files or [],
                "query": query,
                "budget_tokens": 4000,
            },
            access_context=_brain_context(org_id, jwt),
            timeout_s=0.5,
        ),
        timeout_s=0.55,
        label="ide_guidance",
    )


async def search_atoms(
    *,
    org_id: int,
    query: str,
    project_id: str | int | None = None,
    repos: list[str] | None = None,
    atom_types: list[str] | None = None,
    limit: int = 10,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """Semantic Brain search for AutoFix context. Returns ``None`` on outage."""
    if not getattr(flags, "autofix", False):
        return None
    body: dict[str, Any] = {
        "org_id": org_id,
        "query": query[:2000],
        "atom_types": atom_types or ["code", "decision", "verification"],
        "limit": max(1, min(int(limit or 10), 25)),
    }
    if project_id is not None:
        body["project_id"] = str(project_id)
    repo_scopes = [str(repo) for repo in (repos or []) if str(repo).strip()]
    if repo_scopes:
        body["repos"] = repo_scopes[:20]
    client = bridge_brain_api()
    return await _safe_request(
        client.post(
            "/v1/search",
            body,
            access_context=_brain_context(org_id, jwt, repo_scopes=repo_scopes or None),
            timeout_s=0.75,
        ),
        timeout_s=0.8,
        label="autofix_search",
    )


async def submit_feedback(
    *,
    org_id: int,
    feedback: Mapping[str, Any] | None = None,
    jwt: str | None = None,
    **fields: Any,
) -> dict[str, Any] | None:
    """Submit AutoFix outcome feedback to Brain. Best-effort and fail-open."""
    if not getattr(flags, "autofix", False):
        return None
    body: dict[str, Any] = {"org_id": org_id}
    if feedback:
        body.update(dict(feedback))
    body.update({key: value for key, value in fields.items() if value is not None})
    client = bridge_brain_api()
    return await _safe_request(
        client.post(
            "/v1/feedback",
            body,
            access_context=_brain_context(org_id, jwt),
            timeout_s=0.75,
        ),
        timeout_s=0.8,
        label="autofix_feedback",
    )


async def verify_agent_action(
    *,
    org_id: int,
    change_id: str,
    agent: Mapping[str, Any],
    proposed_action: Mapping[str, Any],
    explain: bool = False,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.verify_agent:
        return None
    timeout_s = 2.0 if explain else 0.6
    client = bridge_brain_api()
    return await _safe_request(
        client.post(
            f"/v1/changes/{change_id}/verify{'?explain=true' if explain else ''}",
            {
                "org_id": org_id,
                "agent": dict(agent),
                "proposed_action": dict(proposed_action),
            },
            access_context=_brain_context(org_id, jwt),
            timeout_s=timeout_s,
        ),
        timeout_s=timeout_s + 0.05,
        label="verify_agent",
    )


async def pr_review_bundle(
    *,
    org_id: int,
    pr_id: str,
    change_id: str | None,
    files: list[str] | None,
    repo: str | None = None,
    diff_summary: str | None = None,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """Pull the PR-review assembler bundle from Brain.

    ``repo`` and ``diff_summary`` let the assembler's vector + graph
    expansion ground retrieval in the actual change. Without them the
    bundle falls back to org-level context only and produces noisier
    "Brain context" sections in the orchestrator prompt.
    """
    if not flags.pr_analysis:
        return None
    body: dict[str, Any] = {
        "strategy": "pr_review",
        "org_id": org_id,
        "pr_id": pr_id,
        "change_id": change_id,
        "files": files or [],
        "budget_tokens": 8000,
    }
    if repo:
        body["repo"] = repo
    if diff_summary:
        body["diff_summary"] = diff_summary[:4000]
    client = bridge_brain_api()
    return await _safe_request(
        client.post(
            "/v1/context",
            body,
            access_context=_brain_context(org_id, jwt),
            timeout_s=0.8,
        ),
        timeout_s=0.85,
        label="pr_review",
    )


async def request_phase3_baseline(
    *,
    org_id: int,
    project_id: str,
    version: str | int,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.phase3:
        return None
    client = bridge_brain_api()
    return await _safe_request(
        client.post(
            "/v1/query",
            {
                "query": "phase3.baseline",
                "org_id": org_id,
                "project_id": project_id,
                "version": str(version),
            },
            access_context=_brain_context(org_id, jwt),
            timeout_s=1.5,
        ),
        timeout_s=1.55,
        label="phase3_baseline",
    )


async def fetch_provenance(
    *,
    org_id: int,
    change_id: str,
    explain: bool = False,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.provenance:
        return None
    qs = "?explain=true" if explain else ""
    client = bridge_brain_api()
    return await _safe_request(
        client.get(
            f"/v1/changes/{change_id}/provenance{qs}",
            params={"org_id": org_id},
            access_context=_brain_context(org_id, jwt),
        ),
        timeout_s=3.0,
        label="fetch_provenance",
    )


async def fetch_agent_lineage(
    *,
    org_id: int,
    agent_id: str,
    since: str = "90d",
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """Fetch a single agent's lineage from Brain.

    Returns:
        - ``None`` when Brain is offline / timed out / 5xx'd (true outage).
        - ``{"items": [], "count": 0, "since": since}`` when Brain responded
          with either an empty result or a 4xx — the caller should surface this
          as "no activity yet" rather than "Brain disabled", so dashboards
          stay friendly when the org simply has no AI data.
    """
    if not flags.provenance:
        return None
    client = bridge_brain_api()
    result = await _safe_request(
        client.get(
            f"/v1/agent-actions/{agent_id}/lineage",
            params={"org_id": org_id, "since": since},
            access_context=_brain_context(org_id, jwt),
            return_error=True,
        ),
        timeout_s=5.0,
        label="fetch_agent_lineage",
    )
    if result is None:
        return None
    if _is_brain_error(result):
        status_code = int(result.get("_status") or 0)
        # 5xx = real outage → propagate as None so callers fall back gracefully.
        if status_code >= 500:
            return None
        # 4xx (e.g. 404 unknown agent, 422 contract mismatch) → treat as empty
        # so widgets render the "awaiting data" empty state instead of "Brain
        # disabled". The platform proxy already enforces auth.
        return {"items": [], "count": 0, "since": since}
    if not isinstance(result, dict):
        return None
    return result


async def fetch_agent_actions(
    *,
    org_id: int,
    since: str | None = None,
    human_review: bool | None = None,
    limit: int = 100,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """Cross-agent provenance report from Brain."""
    if not flags.provenance:
        return None
    params: dict[str, Any] = {"org_id": org_id, "limit": limit}
    if since:
        params["since"] = since
    if human_review is not None:
        params["human_review"] = str(human_review).lower()
    client = bridge_brain_api()
    return await _safe_request(
        client.get("/v1/agent-actions", params=params, jwt=jwt),
        timeout_s=5.0,
        label="fetch_agent_actions",
    )


# ── Change-view proxies (used by the platform-side governance routes) ──────


_BRAND_FRAMEWORK_LABELS = {
    "soc2": "SOC 2",
    "soc_2": "SOC 2",
    "iso27001": "ISO 27001",
    "iso_27001": "ISO 27001",
    "eu_ai_act": "EU AI Act",
    "eu-ai-act": "EU AI Act",
    "euaiact": "EU AI Act",
}


def framework_label(framework: str | None) -> str:
    """Return a human-friendly framework label."""
    if not framework:
        return "SOC 2"
    key = str(framework).strip().lower().replace(" ", "_")
    return _BRAND_FRAMEWORK_LABELS.get(key, framework)


def _coerce_iso8601(value: Any) -> str | None:
    """Best-effort conversion of Brain's loosely-typed timestamps to ISO 8601."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, (int, float)):
        try:
            seconds = value / 1000.0 if value > 10**12 else float(value)
            return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        except (OSError, OverflowError, ValueError):
            return None
    if isinstance(value, str):
        trimmed = value.strip()
        if not trimmed:
            return None
        if "<" in trimmed and ">" in trimmed:
            return None
        if len(trimmed) < 4 or not trimmed[:4].isdigit():
            return None
        return trimmed
    return None


def _is_placeholder(value: Any) -> bool:
    text = str(value or "").strip()
    return text.startswith("<") and text.endswith(">")


def _clean_text_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or _is_placeholder(text):
        return None
    return text


def _coerce_text_list(value: Any, *, limit: int = 5) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        item = _clean_text_value(value)
        return [item] if item else []
    if not isinstance(value, (list, tuple)):
        return []
    items: list[str] = []
    for raw in value:
        if isinstance(raw, Mapping):
            text = (
                _clean_text_value(raw.get("description"))
                or _clean_text_value(raw.get("message"))
                or _clean_text_value(raw.get("code"))
                or _clean_text_value(raw.get("reason"))
            )
        else:
            text = _clean_text_value(raw)
        if text:
            items.append(text)
        if len(items) >= limit:
            break
    return items


def _coerce_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _normalise_readiness_score(value: Any) -> float | None:
    score = _coerce_float(value)
    if score is None:
        return None
    if 0 < score <= 1:
        score *= 100
    return max(0.0, min(100.0, score))


def _readiness_blocker_details(payload: Mapping[str, Any], item: Mapping[str, Any]) -> dict[str, Any]:
    components = payload.get("readiness_components")
    if not isinstance(components, Mapping):
        components = {}
    missing_signals = _coerce_text_list(
        payload.get("readiness_missing_signals")
        or payload.get("missing_signals")
        or components.get("missing_signals")
        or item.get("missing_signals")
    )
    reasons_raw = (
        payload.get("readiness_reasons")
        or payload.get("reasons")
        or components.get("reasons")
        or item.get("reasons")
    )
    reasons = _coerce_text_list(reasons_raw)
    has_critical_risk = bool(
        payload.get("has_critical_risk")
        or payload.get("critical_risk")
        or components.get("has_critical_risk")
        or any(
            isinstance(reason, Mapping) and str(reason.get("severity") or "").lower() == "critical"
            for reason in (reasons_raw if isinstance(reasons_raw, (list, tuple)) else [])
        )
    )
    confidence = _coerce_float(
        payload.get("readiness_confidence")
        or payload.get("confidence")
        or item.get("confidence")
    )
    top_blocker = (
        _clean_text_value(payload.get("top_blocker"))
        or _clean_text_value(payload.get("readiness_top_blocker"))
        or (reasons[0] if reasons else None)
        or (missing_signals[0] if missing_signals else None)
    )
    if not top_blocker and has_critical_risk:
        top_blocker = "Critical risk detected"
    if not top_blocker and confidence is not None and confidence < 0.6:
        top_blocker = "Low readiness confidence"
    return {
        "readiness_blocker": top_blocker,
        "readiness_confidence": confidence,
        "readiness_missing_signals": missing_signals,
        "readiness_has_critical_risk": has_critical_risk,
    }


def normalise_change_item(item: Mapping[str, Any]) -> dict[str, Any]:
    """Project a Brain Change atom into the stable shape the dashboard uses."""
    payload: Mapping[str, Any] = item.get("payload") or {}
    change_id = str(item.get("id") or payload.get("change_id") or "")
    short_id = change_id[-6:] if change_id else ""

    pr_number_raw = payload.get("pr_number") or item.get("pr_number")
    try:
        pr_number: int | None = int(pr_number_raw) if pr_number_raw is not None else None
    except (TypeError, ValueError):
        pr_number = None

    repo_name = _clean_text_value(payload.get("repo_name") or payload.get("repo") or item.get("repo_name"))
    repo_url = _clean_text_value(payload.get("repo_url") or payload.get("repository_url") or item.get("repo_url"))
    branch = _clean_text_value(payload.get("branch") or payload.get("source_branch") or item.get("branch"))
    owner = _clean_text_value(
        payload.get("primary_owner")
        or payload.get("owner")
        or payload.get("author")
        or payload.get("actor")
        or item.get("owner")
        or item.get("author")
    )

    display_title = (
        _clean_text_value(payload.get("title"))
        or _clean_text_value(payload.get("display_title"))
        or _clean_text_value(item.get("title"))
        or (f"PR #{pr_number}" if pr_number else None)
        or (f"{repo_name} · {branch}" if repo_name and branch else None)
        or "(untitled)"
    )

    status = payload.get("status") or item.get("status")
    readiness_band = payload.get("readiness_band") or item.get("readiness_band")
    readiness_score_raw = payload.get("readiness_score") or item.get("readiness_score")
    readiness_score = _normalise_readiness_score(readiness_score_raw)

    risk_count = int(payload.get("risk_count") or item.get("risk_count") or 0)
    decision_count = int(payload.get("decision_count") or item.get("decision_count") or 0)

    last_event_at = _coerce_iso8601(payload.get("last_event_at") or payload.get("updated_at") or item.get("updated_at"))

    url: str | None = None
    if repo_url and pr_number:
        url = f"{str(repo_url).rstrip('/')}/pull/{pr_number}"
    elif pr_number and repo_name and "/" in str(repo_name):
        url = f"https://github.com/{repo_name}/pull/{pr_number}"

    blocker_details = _readiness_blocker_details(payload, item)

    return {
        "change_id": change_id,
        "short_id": short_id,
        "display_title": display_title,
        "title": display_title,
        "pr_number": pr_number,
        "repo_name": repo_name,
        "branch": branch,
        "status": status,
        "readiness_band": readiness_band,
        "readiness_score": readiness_score,
        "risk_count": risk_count,
        "decision_count": decision_count,
        "owner": owner,
        "last_event_at": last_event_at,
        "updated_at": last_event_at,
        "url": url,
        **blocker_details,
    }


async def fetch_changes(
    *,
    org_id: int,
    status: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
    owner: str | None = None,
    band: str | None = None,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """List changes for the change-view UI. Returns ``None`` on Brain outage."""
    if not flags.provenance:
        return None
    params: dict[str, Any] = {"org_id": org_id, "limit": limit}
    if status:
        params["status"] = status
    if cursor:
        params["cursor"] = cursor
    if owner:
        params["owner"] = owner
    if band:
        params["band"] = band
    client = bridge_brain_api()
    return await _safe_request(
        client.get("/v1/changes", params=params, access_context=_brain_context(org_id, jwt)),
        timeout_s=5.0,
        label="fetch_changes",
    )


async def resolve_change_id(
    *,
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    jwt: str | None = None,
) -> str | None:
    """Resolve the canonical Brain ``change_id`` for a (repo, PR) pair."""
    if not flags.provenance:
        return None
    try:
        listing = await fetch_changes(
            org_id=org_id,
            status="open",
            limit=50,
            jwt=jwt,
        )
    except Exception:
        log.debug("resolve_change_id fetch_changes failed", exc_info=True)
        return None
    if not listing or not isinstance(listing, dict):
        return None
    items = listing.get("items") or []
    repo_lower = (repo_full_name or "").lower()
    for raw in items:
        try:
            item = normalise_change_item(raw)
        except Exception:
            continue
        if not item.get("change_id"):
            continue
        item_repo = (item.get("repo_name") or "").lower()
        if item_repo != repo_lower:
            continue
        if int(item.get("pr_number") or 0) != int(pr_number):
            continue
        return str(item["change_id"])
    return None


async def fetch_change(
    *,
    org_id: int,
    change_id: str,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.provenance:
        return None
    client = bridge_brain_api()
    return await _safe_request(
        client.get(f"/v1/changes/{change_id}", params={"org_id": org_id}, access_context=_brain_context(org_id, jwt)),
        timeout_s=5.0,
        label="fetch_change",
    )


async def fetch_change_timeline(
    *,
    org_id: int,
    change_id: str,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.provenance:
        return None
    client = bridge_brain_api()
    return await _safe_request(
        client.get(
            f"/v1/changes/{change_id}/timeline",
            params={"org_id": org_id},
            access_context=_brain_context(org_id, jwt),
        ),
        timeout_s=5.0,
        label="fetch_change_timeline",
    )


async def fetch_change_graph(
    *,
    org_id: int,
    change_id: str,
    limit: int = 120,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.provenance:
        return None
    client = bridge_brain_api()
    return await _safe_request(
        client.get(
            f"/v1/changes/{change_id}/graph",
            params={"org_id": org_id, "limit": limit},
            access_context=_brain_context(org_id, jwt),
        ),
        timeout_s=5.0,
        label="fetch_change_graph",
    )


async def fetch_graph_overview(
    *,
    org_id: int,
    limit: int = 120,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.provenance:
        return None
    client = bridge_brain_api()
    return await _safe_request(
        client.get(
            "/v1/changes/graph/overview",
            params={"org_id": org_id, "limit": limit},
            access_context=_brain_context(org_id, jwt),
        ),
        timeout_s=5.0,
        label="fetch_graph_overview",
    )


async def fetch_project_graph(
    *,
    org_id: int,
    project_id: int,
    repos: list[str],
    limit: int = 300,
    atom_type: str | None = None,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.provenance:
        return None
    repo_scopes = sorted({str(repo) for repo in repos if str(repo).strip()})
    if not repo_scopes:
        return {"project_id": project_id, "nodes": [], "edges": []}
    params: dict[str, Any] = {"org_id": org_id, "repo": repo_scopes, "limit": limit}
    if atom_type:
        params["atom_type"] = atom_type
    client = bridge_brain_api()
    result = await _safe_request(
        client.get("/v1/projects/graph", params=params, jwt=jwt),
        timeout_s=5.0,
        label="fetch_project_graph",
    )
    if isinstance(result, dict):
        result.setdefault("project_id", project_id)
    return result


async def fetch_review_queue(
    *,
    org_id: int,
    status: str | None = "pending",
    limit: int = 100,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.provenance:
        return None
    params: dict[str, Any] = {"org_id": org_id, "limit": limit}
    if status:
        params["status"] = status
    client = bridge_brain_api()
    return await _safe_request(
        client.get("/v1/review-queue", params=params, jwt=jwt),
        timeout_s=5.0,
        label="fetch_review_queue",
    )
    if result is None:
        return None
    if _is_brain_error(result):
        status_code = int(result.get("_status") or 0)
        if status_code >= 500:
            return None
        return {"items": [], "count": 0}
    if not isinstance(result, dict):
        return None
    return result


async def compliance_evidence(
    *,
    org_id: int,
    framework: str,
    scope: str | None,
    period: str,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.compliance:
        return None
    client = bridge_brain_api()
    return await _safe_request(
        client.post(
            "/v1/compliance/evidence",
            {
                "org_id": org_id,
                "framework": framework,
                "scope": scope,
                "period": period,
            },
            access_context=_brain_context(org_id, jwt),
            timeout_s=5.0,
        ),
        timeout_s=5.05,
        label="compliance_evidence",
    )


async def compliance_export(
    *,
    org_id: int,
    framework: str,
    scope: str | None,
    period: str,
    format: str,
    narratives: bool = False,
    remediation: bool = False,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.compliance:
        return None
    client = bridge_brain_api()
    return await _safe_request(
        client.post(
            "/v1/compliance/export",
            {
                "org_id": org_id,
                "framework": framework,
                "scope": scope,
                "period": period,
                "format": format,
                "narratives": narratives,
                "remediation": remediation,
            },
            access_context=_brain_context(org_id, jwt),
            timeout_s=30.0,
        ),
        timeout_s=30.05,
        label="compliance_export",
    )


async def compliance_coverage(
    *,
    org_id: int,
    framework: str,
    since: str = "90d",
    remediation: bool = False,
    executive: bool = False,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.compliance:
        return None
    client = bridge_brain_api()
    return await _safe_request(
        client.get(
            "/v1/compliance/coverage",
            params={
                "org_id": org_id,
                "framework": framework,
                "since": since,
                "remediation": str(remediation).lower(),
                "executive": str(executive).lower(),
            },
            access_context=_brain_context(org_id, jwt),
        ),
        timeout_s=5.0,
        label="compliance_coverage",
    )


async def compliance_gaps_detail(
    *,
    org_id: int,
    framework: str,
    since: str = "90d",
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """Richer than today's coverage drilldown — returns ThreatAtoms with no evidence link.

    Plan §4.1: this is the "where do we still have gaps?" question that
    auditors ask. We hit the dedicated Brain endpoint
    (``/v1/compliance/gaps-detail``) which walks ``ThreatAtom`` rows and
    only keeps the ones that are NOT joined to any evidence atom
    (``EvidenceAtom`` / ``GovernanceTraceAtom`` / ``ReviewAtom``). This is
    a strict superset of :func:`compliance_coverage` with
    ``executive=true&remediation=true`` — that older path is kept as a
    soft fallback for Brain builds that haven't shipped the dedicated
    route yet.
    """
    if not flags.compliance:
        return None
    client = bridge_brain_api()
    result = await _safe_request(
        client.post(
            "/v1/compliance/gaps-detail",
            {
                "org_id": org_id,
                "framework": framework,
                "since": since,
            },
            access_context=_brain_context(org_id, jwt),
            timeout_s=8.0,
        ),
        timeout_s=8.05,
        label="compliance_gaps_detail",
    )
    if result is None or _is_brain_error(result):
        # Older Brain builds: fall back to the coverage call with the same
        # framework / since so the page still renders something useful.
        return await compliance_coverage(
            org_id=org_id,
            framework=framework,
            since=since,
            remediation=True,
            executive=True,
            jwt=jwt,
        )
    return result


async def compliance_commitments(
    *,
    org_id: int,
    period: str = "90d",
    customer_id: str | None = None,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """List ``CommitmentAtom`` evidence grouped by customer.

    Each commitment row carries the underlying commitment text, the
    current evidence status (``met`` / ``partial`` / ``missing``), and a
    pointer to the evidence atom(s) that satisfied (or failed to satisfy)
    it. The customer grouping lets the dashboard render a grid of
    ``CustomerAtom × CommitmentAtom`` cells without a second join.
    """
    if not flags.compliance:
        return None
    client = bridge_brain_api()
    body: dict[str, Any] = {"org_id": org_id, "period": period}
    if customer_id:
        body["customer_id"] = customer_id
    return await _safe_request(
        client.post(
            "/v1/compliance/commitments",
            body,
            access_context=_brain_context(org_id, jwt),
            timeout_s=8.0,
        ),
        timeout_s=8.05,
        label="compliance_commitments",
    )


async def compliance_access_review(
    *,
    org_id: int,
    period: str = "90d",
    unused_threshold_days: int = 60,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """Walk ``AccessGrantAtom`` + ``JitAccessAtom`` for an access-review period.

    The Brain endpoint also surfaces a "suggested revocations" block —
    grants whose last_used_at is older than ``unused_threshold_days`` —
    so reviewers can act on the page without a follow-up query.
    """
    if not flags.compliance:
        return None
    client = bridge_brain_api()
    return await _safe_request(
        client.post(
            "/v1/compliance/access-review",
            {
                "org_id": org_id,
                "period": period,
                "unused_threshold_days": unused_threshold_days,
            },
            access_context=_brain_context(org_id, jwt),
            timeout_s=8.0,
        ),
        timeout_s=8.05,
        label="compliance_access_review",
    )


async def compliance_exceptions(
    *,
    org_id: int,
    framework: str | None = None,
    include_expired: bool = False,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """List active ``PolicyExceptionAtom`` rows sorted by ``expires_at``.

    The Brain endpoint returns the rows sorted ascending by
    ``expires_at`` so the dashboard can lead with the next-to-expire
    exception (which is the one auditors care about). Expired rows are
    excluded by default; set ``include_expired=True`` to fetch the
    historical register for evidence purposes.
    """
    if not flags.compliance:
        return None
    client = bridge_brain_api()
    body: dict[str, Any] = {
        "org_id": org_id,
        "include_expired": include_expired,
    }
    if framework:
        body["framework"] = framework
    return await _safe_request(
        client.post(
            "/v1/compliance/exceptions",
            body,
            access_context=_brain_context(org_id, jwt),
            timeout_s=5.0,
        ),
        timeout_s=5.05,
        label="compliance_exceptions",
    )


async def fetch_deploy_atoms(
    *,
    org_id: int,
    period_days: int = 30,
    limit: int = 25,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """List recent ``DeployAtom`` / ``RollbackAtom`` rows for the org.

    Phase 2D (plan §4.2 #4): ``compute_deployment_outcomes`` calls this
    bridge first and falls back to ``PRAnalysisRun`` only when the
    response is empty. Behind the ``provenance`` flag — when Brain is
    off the dashboard transparently uses the SQL fallback.
    """
    if not flags.provenance:
        return None
    client = bridge_brain_api()
    # Reuse the generic atoms-by-type endpoint when it exists; otherwise
    # fall through. Brain's ``/v1/atoms/by-type`` is a thin Cypher walk
    # used by several other dashboards.
    return await _safe_request(
        client.get(
            f"/v1/atoms/by-type?type=deploy&period_days={period_days}&limit={limit}",
            access_context=_brain_context(org_id, jwt),
        ),
        timeout_s=6.0,
        label="fetch_deploy_atoms",
    )


async def compliance_data_flows(
    *,
    org_id: int,
    classification: str | None = None,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """List ``DataClassificationAtom`` overlaid on the service graph.

    The Brain endpoint joins each classification (``pii`` / ``phi`` /
    ``pci`` / etc.) to the ``ServiceAtom``s that touch the labelled
    data. Pass ``classification='pii'`` to scope to a single sensitivity
    bucket; omit to receive the full overlay.
    """
    if not flags.compliance:
        return None
    client = bridge_brain_api()
    body: dict[str, Any] = {"org_id": org_id}
    if classification:
        body["classification"] = classification
    return await _safe_request(
        client.post(
            "/v1/compliance/data-flows",
            body,
            access_context=_brain_context(org_id, jwt),
            timeout_s=8.0,
        ),
        timeout_s=8.05,
        label="compliance_data_flows",
    )


async def verify_audit_chain(
    *,
    org_id: int,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """Re-verify the org's Merkle audit chain.

    Uses the platform's compliance flag (the verify endpoint lives under
    ``/v1/compliance/*`` on Brain). Returns ``None`` only on transport
    failure / 5xx — a 4xx (e.g. unknown org) becomes a structured envelope
    so the caller can distinguish "Brain offline" from "no chain yet".

    The 4xx envelope now also carries ``_brain_status`` / ``_brain_detail``
    so the platform proxy can log Brain's actual error reason without
    leaking it to end users (the user-visible fields stay friendly).
    """
    if not flags.compliance:
        return None
    client = bridge_brain_api()
    result = await _safe_request(
        client.post(
            "/v1/compliance/verify-chain",
            {"org_id": org_id},
            access_context=_brain_context(org_id, jwt),
            timeout_s=10.0,
        ),
        timeout_s=10.05,
        label="verify_audit_chain",
    )
    if result is None:
        return None
    if _is_brain_error(result):
        status_code = int(result.get("_status") or 0)
        if status_code >= 500:
            log.warning(
                "verify_audit_chain brain 5xx",
                extra={
                    "org_id": org_id,
                    "status": status_code,
                    "body": result.get("_body"),
                },
            )
            return None
        body = result.get("_body") or {}
        log.info(
            "verify_audit_chain brain 4xx (no chain yet)",
            extra={"org_id": org_id, "status": status_code, "body": body},
        )
        return {
            "valid": True,
            "verified_rows": 0,
            "break_count": 0,
            "breaks": [],
            "chain_hash": None,
            "_brain_status": status_code,
            "_brain_detail": body if isinstance(body, dict) else None,
        }
    if not isinstance(result, dict):
        return None
    return result


async def compliance_ask(
    *,
    org_id: int,
    question: str,
    framework: str | None = None,
    jwt: str | None = None,
) -> dict[str, Any] | None:
    if not flags.nl_query:
        return None
    client = bridge_brain_api()
    body: dict[str, Any] = {"org_id": org_id, "question": question}
    if framework:
        body["framework"] = framework
    return await _safe_request(
        client.post(
            "/v1/compliance/ask",
            body,
            access_context=_brain_context(org_id, jwt),
            timeout_s=15.0,
        ),
        timeout_s=15.05,
        label="compliance_ask",
    )


# ── Layer 7 — Ask the Brain ────────────────────────────────────────────────


async def ask_brain(
    *,
    org_id: int,
    question: str,
    intent_hint: str | None = None,
    context: dict[str, Any] | None = None,
    budget_tokens: int = 4000,
    explain: bool = False,
    repo_scopes: list[str] | None = None,
    repo_access_mode: str = "all",
    jwt: str | None = None,
) -> dict[str, Any] | None:
    """Route a free-text question to a Brain strategy, return the answer envelope.

    The returned dict is ALREADY the wire envelope for
    :class:`BrainAskResponse`: ``{"answer", "strategy_used", "intent",
    "citations", "confidence", "degraded", "latency_ms", "chain_hash",
    "fallback_path", "explain"?}``.

    Citation filtering follows the repo-RBAC contract: when
    ``repo_access_mode == "allowlist"`` and ``repo_scopes`` is set,
    citations whose underlying atom belongs to a repo not in the
    allowlist are dropped before returning. If after filtering the
    answer would be empty AND no repos are in scope, we return the
    soft "no repos in scope" envelope per plan §4.7.

    Returns ``None`` only when the BRAIN_ASK flag is off — callers
    convert that to the disabled-envelope HTTP response.
    """
    import time

    from services.brain_bridge.intent_router import route
    from services.brain_bridge.pii_safety import redact_payload, redact_text

    if not flags.ask:
        return None

    started = time.perf_counter()
    decision = route(question=question, intent_hint=intent_hint, context=context or {})
    fallback_path: list[str] = [decision.matched_rule]

    # Early-exit: caller has zero allowed repos for an allowlist mode.
    if repo_access_mode == "allowlist" and not repo_scopes:
        return {
            "answer": "No repositories in scope for this query.",
            "strategy_used": decision.strategy,
            "intent": decision.intent,
            "citations": [],
            "confidence": 0.0,
            "degraded": True,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "chain_hash": _ask_receipt_hash(
                org_id=org_id,
                question=question,
                strategy=decision.strategy,
                answer="No repositories in scope for this query.",
                citations=[],
            ),
            "fallback_path": fallback_path,
            "enabled": False,
            "message": "no repos in scope",
            "explain": {"router": _explain(decision)} if explain else None,
        }

    client = bridge_brain_api()
    citations: list[dict[str, Any]] = []
    answer_md: str = ""
    degraded = False
    chain_hash: str | None = None
    strategy_used = decision.strategy

    if decision.strategy == "brain_query":
        # Semantic-search fallback via /v1/search.
        body = {"query": question, "org_id": org_id, "limit": 10}
        res = await _safe_request(
            client.post(
                "/v1/search",
                body,
                access_context=_brain_context(org_id, jwt),
                timeout_s=5.0,
            ),
            timeout_s=5.05,
            label="ask_brain_search",
        )
        if res is None or _is_brain_error(res):
            degraded = True
            answer_md = "Brain semantic search is currently unavailable. No citations could be generated."
            fallback_path.append("search_unavailable")
        else:
            items = (res or {}).get("items") or (res or {}).get("results") or []
            citations = [
                _normalize_citation(
                    {
                        "atom_id": item.get("atom_id") or item.get("id"),
                        "headline": item.get("headline")
                        or item.get("summary")
                        or item.get("title")
                        or item.get("atom_id")
                        or item.get("id"),
                        "url": (item.get("payload") or {}).get("url") or item.get("url"),
                        "type": item.get("type"),
                        "confidence": item.get("score") or item.get("confidence"),
                    }
                )
                for item in items
                if (item.get("atom_id") or item.get("id"))
            ]
            citations = [c for c in citations if c.get("atom_id")]
            answer_md = _render_search_answer(question, citations)
    elif decision.strategy == "compliance_evidence":
        # Compliance path uses the existing /v1/compliance/ask endpoint
        # which already PII-redacts + audit-stamps inside Brain.
        ask_res = await compliance_ask(
            org_id=org_id,
            question=question,
            framework=(context or {}).get("framework"),
            jwt=jwt,
        )
        if not ask_res:
            degraded = True
            answer_md = "Compliance answer unavailable."
            fallback_path.append("compliance_unavailable")
        else:
            answer_md = str(ask_res.get("answer") or "")
            chain_hash = ask_res.get("chain_hash")
    else:
        # All other strategies hit /v1/context with strategy=<name>.
        inputs = decision.merge_inputs(
            {
                "question": question,
                "query": question,
                "budget_tokens": budget_tokens,
                "repo": (context or {}).get("repo"),
                "change_id": (context or {}).get("change_id"),
                "pr_id": str((context or {}).get("pr") or "") or None,
                "files": (context or {}).get("files") or [],
            }
        )
        # Strip Nones — Brain's pydantic models reject explicit nulls.
        inputs = {k: v for k, v in inputs.items() if v not in (None, "")}
        body = {
            "strategy": decision.strategy,
            "org_id": org_id,
            "inputs": inputs,
            "budget_tokens": budget_tokens,
        }
        res = await _safe_request(
            client.post(
                "/v1/context",
                body,
                access_context=_brain_context(org_id, jwt),
                timeout_s=6.0,
            ),
            timeout_s=6.05,
            label=f"ask_brain_{decision.strategy}",
        )
        if res is None or _is_brain_error(res):
            degraded = True
            answer_md = f"Strategy `{decision.strategy}` produced no answer (Brain unreachable or degraded)."
            fallback_path.append(f"{decision.strategy}_unavailable")
        else:
            extras = (res or {}).get("extras") or {}
            answer_md = (
                extras.get("answer_markdown")
                or extras.get("narrative")
                or _render_items_answer(question, (res or {}).get("items") or [])
            )
            raw_citations = extras.get("citations") or [
                {
                    "atom_id": item.get("atom_id"),
                    "headline": item.get("summary") or item.get("atom_id"),
                    "type": item.get("type"),
                    "confidence": item.get("score"),
                    "url": (item.get("payload") or {}).get("url"),
                }
                for item in ((res or {}).get("items") or [])
                if item.get("atom_id")
            ]
            citations = [_normalize_citation(c) for c in raw_citations if isinstance(c, dict)]
            citations = [c for c in citations if c.get("atom_id")]
            chain_hash = res.get("chain_hash") if isinstance(res, dict) else None
            if (res or {}).get("degraded"):
                degraded = True

    # Apply repo-scope citation filter when in allowlist mode.
    if repo_access_mode == "allowlist" and repo_scopes:
        allowed = {r.lower() for r in repo_scopes}
        before = len(citations)
        citations = [c for c in citations if _citation_in_scope(c, allowed)]
        if before and not citations:
            fallback_path.append("rbac_dropped_all_citations")
            degraded = True

    # Last-mile redactor — even if Brain's PII gate regressed we never
    # echo high-confidence secret-shaped strings back.
    answer_md, redactions_text = redact_text(answer_md)
    citations, redactions_payload = redact_payload(citations)
    if redactions_text or redactions_payload:
        fallback_path.append(f"pii_redacted({redactions_text + redactions_payload})")

    confidence = _confidence_from_citations(citations)
    latency_ms = int((time.perf_counter() - started) * 1000)
    if not chain_hash:
        chain_hash = _ask_receipt_hash(
            org_id=org_id,
            question=question,
            strategy=strategy_used,
            answer=answer_md,
            citations=citations,
        )

    envelope: dict[str, Any] = {
        "answer": answer_md,
        "strategy_used": strategy_used,
        "intent": decision.intent,
        "citations": citations,
        "confidence": confidence,
        "degraded": degraded,
        "latency_ms": latency_ms,
        "chain_hash": chain_hash,
        "fallback_path": fallback_path,
    }
    if explain:
        envelope["explain"] = {
            "router": _explain(decision),
            "context": context or {},
            "redactions": redactions_text + redactions_payload,
        }
    return envelope


def _normalize_citation(citation: dict[str, Any]) -> dict[str, Any]:
    """Coerce Brain citation payloads into the shape ``BrainAskCitation`` accepts.

    Brain strategies sometimes return ``atom_id`` or ``headline`` as
    non-strings (ints, dicts, None). The Pydantic response model requires
    strings, so we stringify defensively here. Empty atom_ids are dropped
    by the caller.
    """

    def _to_str(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, (str, int, float)):
            return str(value)
        try:
            return json.dumps(value, sort_keys=True, separators=(",", ":"))
        except Exception:
            return str(value)

    out: dict[str, Any] = dict(citation)
    out["atom_id"] = _to_str(citation.get("atom_id"))
    headline = citation.get("headline") or citation.get("summary") or out["atom_id"]
    out["headline"] = _to_str(headline)
    url = citation.get("url")
    out["url"] = _to_str(url) if url else None
    typ = citation.get("type")
    out["type"] = _to_str(typ) if typ is not None else None
    return out


def _ask_receipt_hash(
    *,
    org_id: int,
    question: str,
    strategy: str,
    answer: str,
    citations: list[dict[str, Any]],
) -> str:
    """Return a deterministic receipt hash when Brain has no native chain hash.

    Compliance paths can return a Merkle-backed audit ``chain_hash`` from
    Brain. Context strategies currently do not, but the public Ask contract
    still promises a verifiable receipt. This hash binds the user-visible
    answer to the exact citation list returned after RBAC and PII filtering.
    """

    payload = {
        "org_id": org_id,
        "question": question,
        "strategy": strategy,
        "answer": answer,
        "citations": citations,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def _explain(decision) -> dict[str, Any]:
    return {
        "intent": decision.intent,
        "strategy": decision.strategy,
        "matched_rule": decision.matched_rule,
        "inputs_overlay": decision.inputs_overlay,
    }


def _confidence_from_citations(citations: list[dict[str, Any]]) -> float:
    if not citations:
        return 0.0
    vals = []
    for c in citations:
        try:
            vals.append(float(c.get("confidence") or 0.5))
        except (TypeError, ValueError):
            continue
    if not vals:
        return 0.5
    # Simple mean is enough for V1; tune later.
    return round(sum(vals) / len(vals), 3)


def _citation_in_scope(citation: dict[str, Any], allowed: set[str]) -> bool:
    """True when the citation's repo is in the allowlist (or no repo)."""
    repo = (citation.get("repo") or "").strip().lower()
    if not repo:
        # We can't determine the repo from the citation envelope — allow
        # it through. Tighten this only once every atom has ``repo``
        # populated (plan §4.4).
        return True
    return repo in allowed


def _render_search_answer(question: str, citations: list[dict[str, Any]]) -> str:
    if not citations:
        return (
            f"No matches in Brain for: _{question}_.\n\n"
            "Try a more specific question (file path, service name, or change id)."
        )
    lines = [f"### Brain search results for: _{question}_", ""]
    for c in citations[:10]:
        head = c.get("headline") or c.get("atom_id")
        lines.append(f"- {head}")
    return "\n".join(lines)


def _render_items_answer(question: str, items: list[dict[str, Any]]) -> str:
    if not items:
        return f"No supporting atoms found in Brain for: _{question}_."
    lines = [f"### Brain answer for: _{question}_", ""]
    for it in items[:10]:
        head = it.get("summary") or it.get("atom_id")
        lines.append(f"- {head}")
    return "\n".join(lines)


__all__ = [
    "ask_brain",
    "enrich_governance_response",
    "pr_review_bundle",
    "verify_agent_action",
    "verify_audit_chain",
    "search_atoms",
    "submit_feedback",
    "request_phase3_baseline",
    "fetch_provenance",
    "fetch_agent_lineage",
    "fetch_agent_actions",
    "fetch_changes",
    "resolve_change_id",
    "fetch_change",
    "fetch_change_timeline",
    "fetch_change_graph",
    "fetch_review_queue",
    "compliance_access_review",
    "compliance_ask",
    "compliance_commitments",
    "compliance_coverage",
    "compliance_data_flows",
    "compliance_evidence",
    "compliance_exceptions",
    "compliance_export",
    "compliance_gaps_detail",
    "framework_label",
    "normalise_change_item",
]
