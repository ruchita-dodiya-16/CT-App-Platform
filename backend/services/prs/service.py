from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import httpx
import jwt

from core.config import Settings, get_settings
from services.brain_bridge.client import BrainAccessContext
from services.brain_bridge.identity import _stable_change_id
from services.brain_bridge.read_proxy import (
    access_context_headers,
    mint_user_brain_jwt,
)
from services.prs.contracts import (
    PRSBand,
    PRSCIGateDecision,
    PRSCIGateRequest,
    PRSIfMergedSummary,
    PRSMcpReadinessRequest,
    PRSMcpReadinessResponse,
    PRSPresentationRequest,
    PRSPublicListItem,
    PRSPublicPresentationResponse,
    PRSPublicProjectChangesResponse,
    PRSPublicProjectSummaryResponse,
    PRSPublicProjectTimeseriesItem,
    PRSPublicProjectTimeseriesResponse,
    PRSRenderedComment,
    PRSWindow,
)

logger = logging.getLogger(__name__)


class PRSServiceError(RuntimeError):
    def __init__(self, detail: str, *, status_code: int = 503) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class PRSDisabledError(PRSServiceError):
    pass


class PRSNotFoundError(PRSServiceError):
    pass


_REASON_LABELS: dict[str, str] = {
    "agent_low_track_record": "Recent agent track record lowers confidence.",
    "service_high_blast_radius": "The change touches a high-impact area.",
    "human_review_coverage_low": "Human review coverage is still too thin.",
    "repeated_antipattern_detected": "Repeated risky patterns were detected.",
    "rollback_history_in_window": "Recent rollback history raises release risk.",
    "policy_violation": "A policy requirement is currently failing.",
    "introduces_known_risk": "The change introduces a known risk.",
    "kev_match": "The change overlaps with known exploited risk.",
    "ci_failed_overriding_priors": "CI is failing and overrides stronger priors.",
    "ci_missing_for_change": "CI evidence is missing for this change.",
    "ci_not_configured": "CI is not configured for this path yet.",
    "service_criticality_missing": "Service criticality evidence is missing.",
    "novel_change_low_precedent_evidence": "There is little precedent for this change.",
    "novel_org_priors_in_use": "Org priors are sparse for this kind of change.",
    "massive_refactor_blast_radius": "The refactor size increases blast radius.",
    "infra_only_pr": "Infrastructure-only changes still need operational evidence.",
    "tier0_autonomous_block": "Tier-0 impact requires stronger safeguards.",
    "low_confidence_blocked": "The score is blocked because confidence is low.",
    "contradiction_detected": "Signals conflict and need review before release.",
    "ai_generated_no_track_record": "Automation lacks enough track record here.",
    "ci_pass_rate_high": "CI history is strong for similar changes.",
    "precedent_clean_high": "Similar changes have landed cleanly before.",
    "policy_pass_high": "Required policy checks are passing.",
    "human_review_complete": "Human review coverage is complete.",
    "agent_track_record_high": "Recent agent track record is strong.",
    "hotfix_override_warn": "Hotfix context still warrants review.",
}

_IMPROVEMENT_LABELS: dict[str, str] = {
    "ci_missing_for_change": "Add or restore CI evidence for this change.",
    "ci_not_configured": "Configure CI coverage for this path.",
    "service_criticality_missing": "Record service criticality for the affected area.",
    "human_review_coverage_low": "Add a focused human review before merge.",
    "policy_violation": "Resolve the failing policy requirement.",
    "introduces_known_risk": "Mitigate the known risk before release.",
    "low_confidence_blocked": "Add stronger evidence to raise confidence.",
    "novel_change_low_precedent_evidence": "Add tests or rollout evidence for this novel change.",
}


def _surface_flag(surface: Literal["ui", "pr_comment", "ci_check", "mcp_tool"], settings: Settings) -> bool:
    return {
        "ui": settings.PRS_PLATFORM_UI_ENABLED,
        "pr_comment": settings.PRS_PLATFORM_PR_COMMENT_ENABLED,
        "ci_check": settings.PRS_PLATFORM_CI_ENABLED,
        "mcp_tool": settings.PRS_PLATFORM_MCP_ENABLED,
    }[surface]


def _gate_label(value: str) -> str:
    return {
        "READY": "Ready",
        "NOT_READY": "Not Ready",
    }.get(value, "Needs Review")


def _humanize_fallback(code: str) -> str:
    cleaned = (code or "").replace("address_", "").replace("_", " ").strip()
    if not cleaned:
        return "Additional evidence is needed."
    return cleaned[:1].upper() + cleaned[1:] + "."


def humanize_reason(code: str) -> str:
    return _REASON_LABELS.get(code, _humanize_fallback(code))


def humanize_improvement(code: str) -> str:
    normalized = (code or "").replace("address_", "")
    return _IMPROVEMENT_LABELS.get(normalized, _humanize_fallback(normalized))


def build_change_ref(
    *,
    org_id: int,
    project_id: str,
    change_id: str,
    snapshot_atom_id: str | None,
    settings: Settings | None = None,
) -> str:
    cfg = settings or get_settings()
    issued_at = int(time.time())
    return jwt.encode(
        {
            "sub": "prs-change-ref",
            "org_id": org_id,
            "project_id": project_id,
            "change_id": change_id,
            "snapshot_atom_id": snapshot_atom_id,
            "iat": issued_at,
            "exp": issued_at + 3600,
        },
        cfg.JWT_SECRET,
        algorithm=cfg.JWT_ALGORITHM,
    )


def decode_change_ref(change_ref: str, *, settings: Settings | None = None) -> dict[str, Any]:
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(
            change_ref,
            cfg.JWT_SECRET,
            algorithms=[cfg.JWT_ALGORITHM],
        )
    except jwt.PyJWTError as exc:
        raise PRSServiceError("invalid change reference", status_code=400) from exc
    if payload.get("sub") != "prs-change-ref":
        raise PRSServiceError("invalid change reference", status_code=400)
    return payload


def _summary_line(*, score: int, gate_recommendation: str) -> str:
    return f"{score}/100 · {_gate_label(gate_recommendation)}"


def _project_id(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _ensure_enabled(
    surface: Literal["ui", "pr_comment", "ci_check", "mcp_tool"],
    *,
    settings: Settings,
) -> None:
    if not settings.PRS_PLATFORM_ENABLED:
        raise PRSDisabledError("PRS platform capability disabled", status_code=503)
    if not _surface_flag(surface, settings):
        raise PRSDisabledError(f"PRS {surface} surface disabled", status_code=503)


def _mint_service_brain_jwt(*, org_id: int, settings: Settings) -> str:
    secret = settings.BRAIN_API_USER_JWT_SECRET
    if not secret:
        raise PRSServiceError("brain user jwt secret not configured", status_code=503)
    now = int(time.time())
    token = jwt.encode(
        {
            "sub": settings.PRS_PLATFORM_SERVICE_SUBJECT,
            "org_id": int(org_id),
            "role": "admin",
            "iss": settings.BRAIN_API_USER_JWT_ISSUER,
            "aud": settings.BRAIN_API_USER_JWT_AUDIENCE,
            "iat": now,
            "exp": now + max(settings.BRAIN_API_USER_JWT_TTL_SECONDS, 60),
            "jti": f"prs-{now}-{org_id}",
        },
        secret,
        algorithm=settings.BRAIN_API_USER_JWT_ALGORITHM,
    )
    return str(token)


def _mint_user_brain_jwt(user: dict, *, settings: Settings) -> str:
    token, _exp = mint_user_brain_jwt(user=user, settings=settings)
    return token


async def _brain_request(
    *,
    method: Literal["GET", "POST"],
    path: str,
    jwt_token: str,
    settings: Settings,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    access_context: BrainAccessContext | None = None,
) -> dict[str, Any]:
    url = f"{settings.BRAIN_API_URL}{path}"
    query_params = {k: v for k, v in (params or {}).items() if v is not None}
    headers = {
        "Authorization": f"Bearer {jwt_token}",
        "Content-Type": "application/json",
    }
    if access_context is not None:
        # brain-api read routes authorize on the platform access context, not
        # only the JWT. Without this header brain-api returns 401, which the
        # bridge surfaces as a 502 to the PRS caller. The header must be HMAC
        # signed (X-Brain-Access-Context-Sig) or brain-api rejects it as a
        # forgery — access_context_headers() returns both.
        headers.update(access_context_headers(access_context.to_payload()))
    try:
        async with httpx.AsyncClient(
            timeout=settings.PRS_PLATFORM_TIMEOUT_SECONDS,
            follow_redirects=False,
            verify=settings.BRAIN_API_VERIFY_TLS,
        ) as client:
            response = await client.request(
                method=method,
                url=url,
                params=query_params or None,
                json=json_body,
                headers=headers,
            )
    except httpx.TimeoutException as exc:
        logger.warning("prs.brain.timeout path=%s", path)
        raise PRSServiceError("PRS upstream timed out", status_code=504) from exc
    except httpx.HTTPError as exc:
        logger.warning("prs.brain.unreachable path=%s error=%s", path, exc.__class__.__name__)
        raise PRSServiceError("PRS upstream unavailable", status_code=502) from exc

    if response.status_code == 404:
        raise PRSNotFoundError("PRS artifact not found", status_code=404)
    if response.status_code >= 400:
        logger.warning("prs.brain.http_error path=%s status=%s", path, response.status_code)
        raise PRSServiceError("PRS upstream request failed", status_code=502)
    try:
        return dict(response.json())
    except ValueError as exc:
        raise PRSServiceError("PRS upstream returned invalid JSON", status_code=502) from exc


def _build_identity_change_id(
    *,
    org_id: int,
    change_id: str | None,
    repo_full_name: str | None,
    pr_number: int | None,
    base_branch: str | None,
    head_sha: str | None,
) -> str:
    if change_id:
        return change_id
    if repo_full_name and pr_number:
        resolved = _stable_change_id(
            org_id=org_id,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            branch=base_branch or "",
            head_sha=head_sha,
        )
        if resolved:
            return resolved
    raise PRSServiceError(
        "change identity requires either change_id or repo_full_name + pr_number",
        status_code=400,
    )


def _projection_summary(raw: dict[str, Any] | None) -> PRSIfMergedSummary | None:
    if not raw:
        return None
    return PRSIfMergedSummary(
        project_score_now=float(raw.get("project_score_now") or 0.0),
        project_score_if_merged=float(raw.get("project_score_if_merged") or 0.0),
        delta=float(raw.get("delta") or 0.0),
    )


def _awaiting_project_summary(
    *,
    project_id: str,
    org_id: int,
    window: PRSWindow,
) -> PRSPublicProjectSummaryResponse:
    return PRSPublicProjectSummaryResponse(
        project_id=project_id,
        org_id=org_id,
        window=window,
        project_score=0.0,
        open_pr_exposure=0.0,
        worst_if_merged=0.0,
        band_distribution={"ready": 0, "warn": 0, "blocked": 0},
        gate_recommendation_distribution={"READY": 0, "NEEDS_REVIEW": 0, "NOT_READY": 0},
        status="awaiting_data",
        awaiting_data=True,
        message="Readiness data is not available for this project yet.",
    )


def _awaiting_project_timeseries(
    *,
    project_id: str,
    view: Literal["sprint", "week", "day"],
) -> PRSPublicProjectTimeseriesResponse:
    return PRSPublicProjectTimeseriesResponse(
        project_id=project_id,
        view=view,
        items=[],
        status="awaiting_data",
        awaiting_data=True,
        message="Readiness timeseries data is not available for this project yet.",
    )


def _awaiting_project_changes(*, project_id: str) -> PRSPublicProjectChangesResponse:
    return PRSPublicProjectChangesResponse(
        project_id=project_id,
        items=[],
        next_cursor=None,
        count=0,
        status="awaiting_data",
        awaiting_data=True,
        message="Readiness change data is not available for this project yet.",
    )


def _awaiting_mcp_readiness(
    *,
    request: PRSMcpReadinessRequest,
    branch: str | None = None,
) -> PRSMcpReadinessResponse:
    return PRSMcpReadinessResponse(
        project_id=request.project_id,
        pr_number=request.pr_number,
        branch=branch or request.base_branch,
        score=0,
        band="warn",
        confidence=0.0,
        gate_recommendation="NEEDS_REVIEW",
        summary="Readiness data is not available for this change yet.",
        gate_rationale="Production readiness has not been computed for this change.",
        top_drivers=[],
        improvement_actions=["Run or wait for readiness analysis before making an automated release decision."],
        if_merged=None,
        status="awaiting_data",
        awaiting_data=True,
        message="Readiness data is not available for this change yet.",
    )


async def _load_surface_bundle(
    *,
    org_id: int,
    change_id: str,
    project_id: str | None,
    target_surface: Literal["ui", "pr_comment", "ci_check", "mcp_tool"],
    jwt_token: str,
    settings: Settings,
    access_context: BrainAccessContext | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]:
    readiness = await _brain_request(
        method="GET",
        path=f"/v2/changes/{change_id}/readiness",
        jwt_token=jwt_token,
        settings=settings,
        access_context=access_context,
    )
    explain = await _brain_request(
        method="GET",
        path=f"/v2/changes/{change_id}/readiness/explain",
        jwt_token=jwt_token,
        settings=settings,
        params={"target_surface": target_surface},
        access_context=access_context,
    )
    resolved_project_id = project_id or _project_id(readiness.get("project_id"))
    projection = None
    if resolved_project_id:
        try:
            projection = await _brain_request(
                method="GET",
                path=f"/v2/projects/{resolved_project_id}/readiness/projection",
                jwt_token=jwt_token,
                settings=settings,
                params={"change_id": change_id},
                access_context=access_context,
            )
        except PRSNotFoundError:
            projection = None
    return readiness, explain, projection


def _presentation_from_bundle(
    *,
    readiness: dict[str, Any],
    explain: dict[str, Any],
    projection: dict[str, Any] | None,
) -> PRSPublicPresentationResponse:
    score = int(readiness.get("score") or 0)
    gate_recommendation = str(readiness.get("gate_recommendation") or explain.get("gate_recommendation") or "NEEDS_REVIEW")
    top_drivers = [str(item) for item in (explain.get("top_drivers_human") or []) if str(item).strip()]
    improvement_actions = [
        str(item) for item in (explain.get("improvement_actions_human") or []) if str(item).strip()
    ]
    return PRSPublicPresentationResponse(
        headline=str(explain.get("headline") or f"PRS {readiness.get('band') or 'warn'} ({score}/100)"),
        summary=str(explain.get("summary_paragraph") or ""),
        summary_line=_summary_line(score=score, gate_recommendation=gate_recommendation),
        score=score,
        band=str(readiness.get("band") or "warn"),  # type: ignore[arg-type]
        confidence=float(readiness.get("confidence") or 0.0),
        gate_recommendation=gate_recommendation,  # type: ignore[arg-type]
        gate_rationale=str(explain.get("gate_rationale_human") or ""),
        top_drivers=top_drivers[:5],
        improvement_actions=improvement_actions[:5],
        if_merged=_projection_summary(projection),
    )


def build_pr_comment_body(presentation: PRSPublicPresentationResponse) -> PRSRenderedComment:
    bullets = presentation.top_drivers[:3]
    actions = presentation.improvement_actions[:3]
    lines = [
        "## Production Readiness Score",
        "",
        f"**{presentation.summary_line}**",
    ]
    if presentation.summary:
        lines.extend(["", presentation.summary.strip()])
    if presentation.gate_rationale:
        lines.extend(["", f"_Why this verdict_: {presentation.gate_rationale.strip()}"])
    if bullets:
        lines.extend(["", "**Top evidence**"])
        lines.extend([f"- {item}" for item in bullets])
    if actions:
        lines.extend(["", "**Best next actions**"])
        lines.extend([f"- {item}" for item in actions])
    if presentation.if_merged is not None:
        lines.extend(
            [
                "",
                (
                    "If merged now: "
                    f"{presentation.if_merged.project_score_if_merged:.1f} project PRS "
                    f"({presentation.if_merged.delta:+.1f} vs current)"
                ),
            ]
        )
    body = "\n".join(lines).strip()
    return PRSRenderedComment(
        body=body[:6000],
        headline=presentation.headline,
        summary_line=presentation.summary_line,
    )


async def get_project_summary_for_user(
    *,
    user: dict,
    project_id: str,
    window: PRSWindow,
    settings: Settings | None = None,
) -> PRSPublicProjectSummaryResponse:
    cfg = settings or get_settings()
    _ensure_enabled("ui", settings=cfg)
    org_id = int(user.get("org_id") or 0)
    try:
        raw = await _brain_request(
            method="GET",
            path=f"/v2/projects/{project_id}/readiness",
            jwt_token=_mint_user_brain_jwt(user, settings=cfg),
            settings=cfg,
            params={"window": window},
            access_context=BrainAccessContext.for_user(user),
        )
    except PRSNotFoundError:
        return _awaiting_project_summary(project_id=project_id, org_id=org_id, window=window)
    awaiting_data = bool(raw.get("awaiting_data"))
    return PRSPublicProjectSummaryResponse(
        project_id=str(raw.get("project_id") or project_id),
        org_id=int(raw.get("org_id") or org_id),
        window=str(raw.get("window") or window),  # type: ignore[arg-type]
        project_score=float(raw.get("project_score") or 0.0),
        open_pr_exposure=float(raw.get("open_pr_exposure") or 0.0),
        worst_if_merged=float(raw.get("worst_if_merged") or 0.0),
        band_distribution=dict(raw.get("band_distribution") or {}),
        gate_recommendation_distribution=dict(raw.get("gate_recommendation_distribution") or {}),
        status="awaiting_data" if awaiting_data else "ok",
        awaiting_data=awaiting_data,
        message=raw.get("message"),
    )


async def get_project_timeseries_for_user(
    *,
    user: dict,
    project_id: str,
    view: Literal["sprint", "week", "day"],
    from_: str,
    to: str,
    settings: Settings | None = None,
) -> PRSPublicProjectTimeseriesResponse:
    cfg = settings or get_settings()
    _ensure_enabled("ui", settings=cfg)
    try:
        raw = await _brain_request(
            method="GET",
            path=f"/v2/projects/{project_id}/readiness/timeseries",
            jwt_token=_mint_user_brain_jwt(user, settings=cfg),
            settings=cfg,
            params={"view": view, "from": from_, "to": to},
            access_context=BrainAccessContext.for_user(user),
        )
    except PRSNotFoundError:
        return _awaiting_project_timeseries(project_id=project_id, view=view)
    items = [
        PRSPublicProjectTimeseriesItem(
            bucket=str(item.get("bucket") or ""),
            project_score=float(item.get("project_score") or 0.0),
            open_pr_exposure=float(item.get("open_pr_exposure") or 0.0),
            mean_confidence=float(item.get("mean_confidence") or 0.0),
            n_changes=int(item.get("n_changes") or 0),
        )
        for item in (raw.get("items") or [])
        if isinstance(item, dict)
    ]
    return PRSPublicProjectTimeseriesResponse(
        project_id=str(raw.get("project_id") or project_id),
        view=str(raw.get("view") or view),  # type: ignore[arg-type]
        items=items,
        status="ok" if items else "awaiting_data",
        awaiting_data=not bool(items),
        message=None if items else "Readiness timeseries data is not available for this project yet.",
    )


async def list_project_changes_for_user(
    *,
    user: dict,
    project_id: str,
    status_filter: str,
    limit: int,
    cursor: str | None,
    settings: Settings | None = None,
) -> PRSPublicProjectChangesResponse:
    cfg = settings or get_settings()
    _ensure_enabled("ui", settings=cfg)
    org_id = int(user.get("org_id") or 0)
    try:
        raw = await _brain_request(
            method="GET",
            path=f"/v2/projects/{project_id}/readiness/changes",
            jwt_token=_mint_user_brain_jwt(user, settings=cfg),
            settings=cfg,
            params={"status": status_filter, "limit": limit, "cursor": cursor},
            access_context=BrainAccessContext.for_user(user),
        )
    except PRSNotFoundError:
        return _awaiting_project_changes(project_id=project_id)
    items: list[PRSPublicListItem] = []
    for item in (raw.get("items") or []):
        if not isinstance(item, dict):
            continue
        items.append(
            PRSPublicListItem(
                change_ref=build_change_ref(
                    org_id=org_id,
                    project_id=project_id,
                    change_id=str(item.get("change_id") or ""),
                    snapshot_atom_id=item.get("snapshot_atom_id"),
                    settings=cfg,
                ),
                pr_number=item.get("pr_number"),
                branch=item.get("branch"),
                change_score=int(item.get("change_score") or 0),
                band=str(item.get("band") or "warn"),  # type: ignore[arg-type]
                impact_weight=float(item.get("impact_weight") or 0.0),
                projected_project_score=float(item.get("projected_project_score") or 0.0),
                gate_recommendation=str(item.get("gate_recommendation") or "NEEDS_REVIEW"),  # type: ignore[arg-type]
                top_drivers=[humanize_reason(str(code)) for code in (item.get("top_driver_codes") or [])][:3],
                improvement_actions=[
                    humanize_improvement(str(code)) for code in (item.get("improvement_codes") or [])
                ][:3],
                change_status=str(item.get("change_status") or "open"),
                last_event_at=datetime.fromisoformat(
                    str(item.get("last_event_at")).replace("Z", "+00:00")
                )
                if item.get("last_event_at")
                else datetime.now(timezone.utc),
            )
        )
    return PRSPublicProjectChangesResponse(
        project_id=str(raw.get("project_id") or project_id),
        items=items,
        next_cursor=raw.get("next_cursor"),
        count=int(raw.get("count") or len(items)),
        status="ok" if items else "awaiting_data",
        awaiting_data=not bool(items),
        message=None if items else "Readiness change data is not available for this project yet.",
    )


async def get_presentation_for_user(
    *,
    user: dict,
    request: PRSPresentationRequest,
    settings: Settings | None = None,
) -> PRSPublicPresentationResponse:
    cfg = settings or get_settings()
    _ensure_enabled("ui", settings=cfg)
    payload = decode_change_ref(request.change_ref, settings=cfg)
    if int(payload.get("org_id") or 0) != int(user.get("org_id") or 0):
        raise PRSServiceError("change reference does not belong to this organization", status_code=403)
    readiness, explain, projection = await _load_surface_bundle(
        org_id=int(payload["org_id"]),
        change_id=str(payload["change_id"]),
        project_id=_project_id(payload.get("project_id")),
        target_surface="ui",
        jwt_token=_mint_user_brain_jwt(user, settings=cfg),
        settings=cfg,
        access_context=BrainAccessContext.for_user(user),
    )
    return _presentation_from_bundle(readiness=readiness, explain=explain, projection=projection)


async def render_mcp_readiness(
    *,
    request: PRSMcpReadinessRequest,
    settings: Settings | None = None,
) -> PRSMcpReadinessResponse:
    cfg = settings or get_settings()
    _ensure_enabled("mcp_tool", settings=cfg)
    change_id = _build_identity_change_id(
        org_id=request.org_id,
        change_id=request.change_id,
        repo_full_name=request.repo_full_name,
        pr_number=request.pr_number,
        base_branch=request.base_branch,
        head_sha=request.head_sha,
    )
    try:
        readiness, explain, projection = await _load_surface_bundle(
            org_id=request.org_id,
            change_id=change_id,
            project_id=request.project_id,
            target_surface="mcp_tool",
            jwt_token=_mint_service_brain_jwt(org_id=request.org_id, settings=cfg),
            settings=cfg,
            access_context=BrainAccessContext.system(request.org_id),
        )
    except PRSNotFoundError:
        return _awaiting_mcp_readiness(request=request)
    presentation = _presentation_from_bundle(readiness=readiness, explain=explain, projection=projection)
    return PRSMcpReadinessResponse(
        project_id=_project_id(readiness.get("project_id")) or request.project_id,
        pr_number=readiness.get("pr_number") or request.pr_number,
        branch=request.base_branch,
        score=presentation.score,
        band=presentation.band,
        confidence=presentation.confidence,
        gate_recommendation=presentation.gate_recommendation,
        summary=presentation.summary,
        gate_rationale=presentation.gate_rationale,
        top_drivers=presentation.top_drivers,
        improvement_actions=presentation.improvement_actions,
        if_merged=presentation.if_merged,
        status="ok",
        awaiting_data=False,
        message=None,
    )


async def evaluate_ci_gate(
    *,
    request: PRSCIGateRequest,
    settings: Settings | None = None,
) -> PRSCIGateDecision:
    cfg = settings or get_settings()
    _ensure_enabled("ci_check", settings=cfg)
    change_id = _build_identity_change_id(
        org_id=request.org_id,
        change_id=request.change_id,
        repo_full_name=request.repo_full_name,
        pr_number=request.pr_number,
        base_branch=request.base_branch,
        head_sha=request.head_sha,
    )
    readiness, explain, projection = await _load_surface_bundle(
        org_id=request.org_id,
        change_id=change_id,
        project_id=request.project_id,
        target_surface="ci_check",
        jwt_token=_mint_service_brain_jwt(org_id=request.org_id, settings=cfg),
        settings=cfg,
        access_context=BrainAccessContext.system(request.org_id),
    )
    presentation = _presentation_from_bundle(readiness=readiness, explain=explain, projection=projection)
    threshold = request.score_threshold if request.score_threshold is not None else cfg.PRS_PLATFORM_CI_SCORE_THRESHOLD
    allowed = presentation.score >= threshold
    if cfg.PRS_PLATFORM_CI_FAIL_ON_NOT_READY and presentation.gate_recommendation == "NOT_READY":
        allowed = False
    reason = (
        f"PRS gate passed at {presentation.score}/100 (threshold {threshold})."
        if allowed
        else f"PRS gate blocked at {presentation.score}/100 (threshold {threshold})."
    )
    if not allowed and cfg.PRS_PLATFORM_CI_FAIL_ON_NOT_READY and presentation.gate_recommendation == "NOT_READY":
        reason += " Deterministic verdict is Not Ready."
    return PRSCIGateDecision(
        allowed=allowed,
        score=presentation.score,
        band=presentation.band,
        confidence=presentation.confidence,
        gate_recommendation=presentation.gate_recommendation,
        threshold=threshold,
        reason=reason,
        summary=presentation.summary,
    )


async def render_pr_comment(
    *,
    org_id: int,
    project_id: str | None,
    change_id: str | None,
    repo_full_name: str | None,
    pr_number: int | None,
    base_branch: str | None,
    head_sha: str | None,
    settings: Settings | None = None,
) -> PRSRenderedComment:
    cfg = settings or get_settings()
    _ensure_enabled("pr_comment", settings=cfg)
    resolved_change_id = _build_identity_change_id(
        org_id=org_id,
        change_id=change_id,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        base_branch=base_branch,
        head_sha=head_sha,
    )
    readiness, explain, projection = await _load_surface_bundle(
        org_id=org_id,
        change_id=resolved_change_id,
        project_id=project_id,
        target_surface="pr_comment",
        jwt_token=_mint_service_brain_jwt(org_id=org_id, settings=cfg),
        settings=cfg,
        access_context=BrainAccessContext.system(org_id),
    )
    return build_pr_comment_body(
        _presentation_from_bundle(readiness=readiness, explain=explain, projection=projection)
    )


def run_sync(awaitable: Any) -> Any:
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    if loop.is_running():
        raise RuntimeError("Cannot run PRS sync helper inside a running event loop")
    return loop.run_until_complete(awaitable)

