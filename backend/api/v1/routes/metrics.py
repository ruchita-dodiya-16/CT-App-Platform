"""AI Engineering Metrics routes.

Phase 2 expands this module from a single POST endpoint (attribution
ingestion) to 13+ GET endpoints covering the full metrics engine,
waste detection, developer/team/feature analytics, PR lifecycle,
and PR lineage chain queries.

Phase 3 adds 4 dashboard-preference endpoints + widget catalog.

Authentication: org-scoped JWT / API key via ``get_current_user``.
Authorization: ``metrics:read`` permission checked on each route.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.schemas.metrics import (
    CodeAttributionResponse,
    DashboardPreferencesRequest,
    DashboardPreferencesResponse,
    DashboardViewCreateRequest,
    DashboardViewResponse,
    DashboardViewsListResponse,
    DashboardViewUpdateRequest,
    DeveloperMetricsResponse,
    EngineeringMetricsResponse,
    FeatureDetailResponse,
    LeadTimeResponse,
    PostPRMetricsResponse,
    PrePRMetricsResponse,
    PRLifecycleResponse,
    PRLineageChainResponse,
    SpendTimeSeriesResponse,
    SystemTemplatesResponse,
    TeamMetricsResponse,
    WasteReportResponse,
    WidgetCatalogResponse,
)
from database.db import get_db
from database.models.governance_models import AgentTrace
from database.models.metrics_models import (
    CodeAttribution,
    DashboardPreference,
    DashboardView,
    DevSession,
)
from services.metrics.attribution_service import (
    ALLOWED_CONTRIBUTOR_TYPES,
    MAX_FILES_PER_REQUEST,
    AttributionValidationError,
    ingest_attribution,
)
from services.rbac import (
    get_current_user,
    require_org_permission,
    require_repo_access,
)

try:
    from services.brain_bridge import (
        compliance_coverage,
        compliance_export,
        compliance_gaps_detail,
        fetch_agent_actions,
        fetch_agent_lineage,
        fetch_change_timeline,
        fetch_provenance,
    )
    from services.brain_bridge import (
        flags as _brain_flags,
    )
    from services.brain_bridge import (
        framework_label as _brain_framework_label,
    )
except Exception:  # pragma: no cover
    _brain_flags = None  # type: ignore[assignment]
    compliance_coverage = None  # type: ignore[assignment]
    compliance_export = None  # type: ignore[assignment]
    compliance_gaps_detail = None  # type: ignore[assignment]
    fetch_agent_actions = None  # type: ignore[assignment]
    fetch_agent_lineage = None  # type: ignore[assignment]
    fetch_change_timeline = None  # type: ignore[assignment]
    fetch_provenance = None  # type: ignore[assignment]
    _brain_framework_label = None  # type: ignore[assignment]

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/metrics")
_metrics_read = Depends(require_org_permission("metrics", "read"))


# ── Pydantic schemas (ingestion — kept here for compat) ──────────


class AttributionFile(BaseModel):
    """Attribution details for a single file span."""

    file_path: str = Field(..., max_length=1000)
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    contributor_type: str = Field("ai", max_length=20)
    model_id: Optional[str] = Field(None, max_length=250)
    content_hash: Optional[str] = Field(None, max_length=64)
    survival_30d: Optional[bool] = None
    ai_line_count: Optional[int] = None
    total_line_count: Optional[int] = None

    @field_validator("contributor_type")
    @classmethod
    def _validate_contributor_type(cls, v: str) -> str:
        if v not in ALLOWED_CONTRIBUTOR_TYPES:
            raise ValueError(f"contributor_type must be one of {sorted(ALLOWED_CONTRIBUTOR_TYPES)}")
        return v


class AgentTraceReport(BaseModel):
    """Payload from IDE agent / MCP tool after commit."""

    conversation_id: Optional[str] = Field(
        None,
        max_length=255,
    )
    repo_name: Optional[str] = Field(
        None,
        max_length=500,
    )
    commit_sha: Optional[str] = Field(
        None,
        max_length=64,
    )
    pr_number: Optional[int] = Field(None, ge=1)
    files: List[AttributionFile] = Field(
        default_factory=list,
        max_length=MAX_FILES_PER_REQUEST,
    )


class AgentTraceReportResponse(BaseModel):
    ok: bool
    inserted: int
    conversation_id: Optional[str] = None


# ── Auth helpers ─────────────────────────────────────────────────


def _require_org_id(
    user: dict = Depends(get_current_user),
) -> int:
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No organisation associated with this token.",
        )
    return int(org_id)


def _get_user_id(
    user: dict = Depends(get_current_user),
) -> Optional[int]:
    uid = user.get("user_id") or user.get("id")
    return int(uid) if uid else None


def _raw_token(user: dict) -> Optional[str]:
    token = user.get("raw_token") or user.get("token") or user.get("access_token")
    return str(token) if token else None


def _severity_distribution(controls: list[dict]) -> dict[str, int]:
    dist: dict[str, int] = {}
    for control in controls:
        severity = str(control.get("severity") or "unknown").lower()
        dist[severity] = dist.get(severity, 0) + int(control.get("gap_count") or len(control.get("gaps") or []))
    return dist


def _oversight_rate(items: list[dict]) -> float:
    if not items:
        return 0.0
    reviewed = 0
    for item in items:
        provenance = item.get("provenance") or item
        if provenance.get("human_verdict") or provenance.get("oversight_model") == "human":
            reviewed += 1
        elif item.get("human_review_count", 0) > 0:
            reviewed += 1
    return round((reviewed / len(items)) * 100, 1)


def _cache_compliance_response(response: Response) -> None:
    response.headers["Cache-Control"] = "max-age=15, stale-while-revalidate=60"


def _compliance_disabled_payload() -> dict:
    return {
        "enabled": False,
        "message": "Compliance signals not enabled for this environment.",
    }


def _awaiting_data_payload(message: str | None = None) -> dict:
    """Payload for the case where Brain is enabled but has no data yet.

    Mirrors the `enabled: true` envelope but tells the widget to render the
    "awaiting AI activity" empty state, with a hint at how to populate it.
    """
    default_msg = (
        "Awaiting AI activity. Connect a repository or invite an IDE plugin to start populating governance signals."
    )
    return {
        "enabled": True,
        "configured": False,
        "awaiting_data": True,
        "has_evidence": False,
        "items": [],
        "ai_change_count": 0,
        "oversight_rate": 0,
        "chain_hash": None,
        "message": message or default_msg,
    }


_FRAMEWORK_LABEL_FALLBACK = {
    "soc2": "SOC 2",
    "iso_27001": "ISO 27001",
    "eu_ai_act": "EU AI Act",
}


def _framework_label(framework: str | None) -> str:
    if _brain_framework_label is not None:
        try:
            return _brain_framework_label(framework)
        except Exception:  # pragma: no cover - defensive
            pass
    if not framework:
        return "SOC 2"
    return _FRAMEWORK_LABEL_FALLBACK.get(str(framework).lower(), str(framework))


def _extract_signed_at(*candidates: Any) -> str | None:
    """Return the first ISO8601 candidate, normalising datetime instances.

    Brain's compliance payloads expose the signature timestamp under several
    keys depending on the surface — ``generated_at`` (coverage), ``signed_at``
    or ``attestation.signed_at`` (exports), or sometimes a ``datetime``.
    """
    for value in candidates:
        if value is None:
            continue
        if isinstance(value, datetime):
            dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        text = str(value).strip()
        if text:
            return text
    return None


def _controls_have_evidence(controls: list[dict[str, Any]] | None) -> bool:
    """Brain returns an empty audit chain hash even when nothing has been
    ingested. Treat the framework as "awaiting data" when *every* control has
    zero records, so the UI can stop showing a meaningless hash to users."""
    if not controls:
        return False
    for control in controls:
        try:
            # Check gap_count as well, since Brain might report gaps without records
            if (
                int(control.get("total_records") or 0) > 0
                or int(control.get("gap_count") or len(control.get("gaps") or [])) > 0
            ):
                return True
        except (TypeError, ValueError):
            continue
    return False


def _period(
    period_start: Optional[datetime] = Query(None),
    period_end: Optional[datetime] = Query(None),
    period_days: Optional[int] = Query(None, ge=1, le=365),
):
    """Resolve query window from explicit dates or a convenience shortcut.

    Priority (highest first):
      1. ``period_start`` + ``period_end``  — explicit ISO datetimes
      2. ``period_days``                    — rolling window ending now
      3. default                             — last 24 hours

    Examples::

        ?period_days=30
        ?period_days=90
        ?period_start=2026-01-01T00:00:00Z&period_end=2026-01-31T23:59:59Z
    """
    now = datetime.now(timezone.utc)
    pe = period_end or now
    if period_start:
        ps = period_start
    elif period_days:
        ps = now - timedelta(days=period_days)
    else:
        ps = now - timedelta(hours=24)
    return ps, pe


# ── Compliance + Provenance KPI endpoints ────────────────────────


@router.get(
    "/compliance/summary",
    response_model=dict,
    summary="Compact compliance coverage summary for dashboard widgets.",
    tags=["Metrics"],
)
async def get_compliance_summary(
    response: Response,
    framework: str = Query("soc2"),
    period_days: int = Query(30, ge=1, le=365),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _brain_flags is None or not _brain_flags.compliance or compliance_coverage is None:
        return _compliance_disabled_payload()

    coverage = await compliance_coverage(
        org_id=org_id,
        framework=framework,
        since=f"{period_days}d",
        remediation=True,
        executive=True,
        jwt=user,
    )
    if coverage is None:
        return _compliance_disabled_payload()

    controls = coverage.get("controls") or []
    top_gaps = sorted(
        [control for control in controls if int(control.get("gap_count") or len(control.get("gaps") or [])) > 0],
        key=lambda control: int(control.get("gap_count") or len(control.get("gaps") or [])),
        reverse=True,
    )[:5]
    has_evidence = _controls_have_evidence(controls)
    awaiting_data = not has_evidence
    # Only suppress the chain hash on the *summary* response. The export route
    # is the audit artifact itself, so it must always carry the signed chain.
    chain_hash = coverage.get("chain_hash") if has_evidence else None
    resolved_framework = coverage.get("framework", framework)
    attestation = coverage.get("attestation") or {}
    signed_at = _extract_signed_at(
        coverage.get("signed_at"),
        coverage.get("generated_at"),
        attestation.get("signed_at") if isinstance(attestation, dict) else None,
        attestation.get("generated_at") if isinstance(attestation, dict) else None,
    )
    return {
        "enabled": True,
        "framework": resolved_framework,
        "framework_label": _framework_label(resolved_framework),
        "period_days": period_days,
        "has_evidence": has_evidence,
        "awaiting_data": awaiting_data,
        "overall_coverage_pct": coverage.get("overall_coverage_pct"),
        "gap_count": coverage.get("gap_count", 0),
        "total_controls": coverage.get("total_controls", len(controls)),
        "fully_compliant_controls": coverage.get("fully_compliant_controls", 0),
        "severity_distribution": _severity_distribution(controls),
        "top_gaps": top_gaps,
        "executive_summary": coverage.get("executive_summary"),
        "remediation": coverage.get("remediation"),
        "chain_hash": chain_hash,
        "generated_at": coverage.get("generated_at"),
        "signed_at": signed_at if has_evidence else None,
    }


_ALLOWED_EXPORT_FORMATS = {"json", "pdf", "csv", "html"}


@router.post(
    "/compliance/export",
    response_model=dict,
    summary="Generate a signed compliance attestation for dashboard workflows.",
    tags=["Metrics"],
)
async def export_compliance_attestation(
    response: Response,
    body: dict[str, Any] = Body(default_factory=dict),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _brain_flags is None or not _brain_flags.compliance or compliance_export is None:
        return _compliance_disabled_payload()

    framework = str(body.get("framework") or "soc2")
    period = str(body.get("period") or "90d")
    # Brain supports json | pdf | csv | html — narrow the contract here so
    # garbage payloads never blow through to Brain.
    format_raw = str(body.get("format") or "json").lower()
    fmt = format_raw if format_raw in _ALLOWED_EXPORT_FORMATS else "json"

    result = await compliance_export(
        org_id=org_id,
        framework=framework,
        scope=body.get("scope"),
        period=period,
        format=fmt,
        narratives=bool(body.get("narratives", False)),
        remediation=bool(body.get("remediation", False)),
        jwt=user,
    )
    if result is None:
        return _compliance_disabled_payload()
    # Brain returns ``content.controls`` for structured exports; if every
    # control still has zero records we tell the UI we are "awaiting data"
    # but, unlike the summary route, we KEEP the chain hash because the
    # export is the audit artifact itself.
    content = result.get("content") if isinstance(result, dict) else None
    controls: list[dict[str, Any]] = []
    if isinstance(content, dict):
        controls = content.get("controls") or []
    has_evidence = _controls_have_evidence(controls)

    attestation = result.get("attestation") if isinstance(result, dict) else None
    signed_at = _extract_signed_at(
        result.get("signed_at") if isinstance(result, dict) else None,
        result.get("generated_at") if isinstance(result, dict) else None,
        attestation.get("signed_at") if isinstance(attestation, dict) else None,
        attestation.get("generated_at") if isinstance(attestation, dict) else None,
        content.get("generated_at") if isinstance(content, dict) else None,
    )

    # Server-side filename keeps the browser download deterministic and
    # avoids the frontend re-inventing the timestamp format.
    extension = {
        "json": "json",
        "pdf": "pdf",
        "csv": "csv",
        "html": "html",
    }.get(fmt, "json")
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"compliance-attestation-{framework}-{ts}.{extension}"

    return {
        "enabled": True,
        "has_evidence": has_evidence,
        "awaiting_data": not has_evidence,
        "framework_label": _framework_label(framework),
        "signed_at": signed_at,
        "format": fmt,
        "content_disposition_filename": filename,
        **result,
    }


def _project_gap(gap: Any, control: dict[str, Any]) -> dict[str, Any] | None:
    """Project a raw Brain gap into the per-control drilldown shape.

    Brain returns gaps as either a list of ``{change_id, reason, ...}`` dicts
    or, sometimes, just a list of change atoms with no reason. We coerce
    the loose shape into something the UI can render without defensive checks.
    """
    if gap is None:
        return None
    if not isinstance(gap, dict):
        # Tolerate "list of change IDs" exports.
        return {
            "gap_id": str(gap),
            "title": f"{control.get('control_name') or control.get('control_id')} — uncategorised gap",
            "reason": None,
            "change_id": str(gap),
            "pr_number": None,
            "repo_name": None,
            "remediation": None,
            "first_seen_at": None,
            "severity": control.get("severity"),
        }
    # Brain's collector produces "missing_fields" gaps with this shape::
    #     {type, control_id, record_key, missing_fields, error?}
    # so we map ``record_key`` -> ``change_id`` and synthesize a human
    # ``reason`` + ``remediation`` from ``missing_fields`` when present.
    change_id = gap.get("change_id") or gap.get("id") or gap.get("atom_id") or gap.get("record_key")
    if change_id is not None and str(change_id).strip().lower() in {"", "unknown", "none", "null"}:
        change_id = None
    pr_raw = gap.get("pr_number")
    try:
        pr_number = int(pr_raw) if pr_raw is not None else None
    except (TypeError, ValueError):
        pr_number = None
    missing_fields = gap.get("missing_fields") or []
    if isinstance(missing_fields, str):
        missing_fields = [missing_fields]
    gap_type = gap.get("type")
    fallback_reason = None
    fallback_remediation = None
    if gap_type == "missing_fields" and missing_fields:
        fallback_reason = "Missing required evidence fields: " + ", ".join(str(f) for f in missing_fields)
        fallback_remediation = (
            "Capture the missing evidence — typically by adding a human "
            "review, attaching an approving DecisionAtom, or completing the "
            "verification advisory — and re-run the coverage collector."
        )
    elif gap_type == "query_error":
        fallback_reason = "Brain coverage query failed for this control: " + str(gap.get("error") or "unknown error")
        fallback_remediation = (
            "Open the brain-api logs filtered by surface "
            "'GET /v1/compliance/coverage' to see the underlying Cypher error."
        )
    return {
        "gap_id": str(
            gap.get("gap_id") or gap.get("id") or f"{control.get('control_id')}::{change_id or gap_type or ''}"
        ),
        "title": (
            gap.get("title")
            or gap.get("control_name")
            or control.get("control_name")
            or control.get("control_id")
            or "Compliance gap"
        ),
        "reason": (gap.get("reason") or gap.get("explanation") or gap.get("message") or fallback_reason),
        "change_id": str(change_id) if change_id else None,
        "pr_number": pr_number,
        "repo_name": gap.get("repo_name") or gap.get("repo"),
        "remediation": (gap.get("remediation") or gap.get("recommended_action") or fallback_remediation),
        "first_seen_at": _extract_signed_at(gap.get("first_seen_at"), gap.get("created_at")),
        "severity": gap.get("severity") or control.get("severity"),
        "missing_fields": [str(f) for f in missing_fields] if missing_fields else None,
        "gap_type": gap_type,
    }


def _project_controls_with_gaps(controls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for control in controls:
        raw_gaps = control.get("gaps") or []
        projected = [g for g in (_project_gap(g, control) for g in raw_gaps) if g is not None]
        gap_count = int(control.get("gap_count") or len(projected))
        if gap_count == 0:
            continue
        out.append(
            {
                "control_id": control.get("control_id"),
                "control_name": control.get("control_name") or control.get("control_id"),
                "severity": control.get("severity") or "recommended",
                "coverage_pct": float(control.get("coverage_pct") or 0),
                "total_records": int(control.get("total_records") or 0),
                "compliant_records": int(control.get("compliant_records") or 0),
                "gap_count": gap_count,
                "gaps": projected,
            }
        )
    # Sort highest gap_count first so the UI naturally bubbles the worst
    # offenders to the top of the accordion list.
    out.sort(key=lambda c: (-c["gap_count"], c.get("control_id") or ""))
    return out


@router.get(
    "/compliance/gaps",
    response_model=dict,
    summary="Per-control compliance gap drilldown.",
    tags=["Metrics"],
)
async def get_compliance_gaps(
    response: Response,
    framework: str = Query("soc2"),
    period_days: int = Query(90, ge=1, le=365),
    control_id: str | None = Query(None),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    """Return the per-control gap drilldown for the governance dashboard.

    Backed by Brain's ``compliance/coverage`` (executive + remediation flags
    forced on). When ``control_id`` is provided we filter to that one
    control — useful for "Open <CC8.1> gaps" deep-links.
    """
    _cache_compliance_response(response)
    if _brain_flags is None or not _brain_flags.compliance or compliance_gaps_detail is None:
        return _compliance_disabled_payload()

    coverage = await compliance_gaps_detail(
        org_id=org_id,
        framework=framework,
        since=f"{period_days}d",
        jwt=user,
    )
    if coverage is None:
        return _compliance_disabled_payload()

    raw_controls = coverage.get("controls") or []
    if control_id:
        raw_controls = [c for c in raw_controls if str(c.get("control_id")) == control_id]
    has_evidence = _controls_have_evidence(coverage.get("controls") or [])
    controls = _project_controls_with_gaps(raw_controls)
    gap_count = sum(c["gap_count"] for c in controls)
    signed_at = _extract_signed_at(
        coverage.get("signed_at"),
        coverage.get("generated_at"),
    )
    return {
        "enabled": True,
        "framework": coverage.get("framework", framework),
        "framework_label": _framework_label(coverage.get("framework", framework)),
        "period_days": period_days,
        "has_evidence": has_evidence,
        "awaiting_data": not has_evidence,
        "summary": {
            "overall_coverage_pct": float(coverage.get("overall_coverage_pct") or 0),
            "gap_count": gap_count,
            "controls_with_gaps": len(controls),
            "total_controls": int(coverage.get("total_controls") or len(coverage.get("controls") or [])),
        },
        "controls": controls,
        "remediation": coverage.get("remediation"),
        "executive_summary": coverage.get("executive_summary"),
        "chain_hash": coverage.get("chain_hash") if has_evidence else None,
        "signed_at": signed_at if has_evidence else None,
    }


@router.get(
    "/compliance/by-pr",
    response_model=dict,
    summary="Provenance receipt and governance posture for one PR-linked change.",
    tags=["Metrics"],
)
async def get_compliance_by_pr(
    response: Response,
    change_id: str | None = Query(None),
    pr_id: str | None = Query(None),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _brain_flags is None or not _brain_flags.provenance or fetch_provenance is None:
        return _compliance_disabled_payload()
    resolved_change_id = change_id or pr_id
    if not resolved_change_id:
        return {"enabled": True, "configured": False, "message": "Select a PR or change to view provenance."}

    provenance = await fetch_provenance(
        org_id=org_id,
        change_id=resolved_change_id,
        explain=True,
        jwt=user,
    )
    if provenance is None:
        # Brain may genuinely be offline OR the change may just not have a
        # provenance record yet (Brain currently returns 404 for that case
        # and our bridge swallows it). We optimistically return the
        # "no provenance recorded" envelope so the widget renders a soft
        # empty state rather than a hard "service unavailable" banner.
        return {
            "enabled": True,
            "configured": True,
            "awaiting_data": True,
            "change_id": resolved_change_id,
            "source_status": _pr_governance_source_status(None, resolved_change_id),
            "message": (
                "No provenance has been recorded for this change yet. "
                "Provenance lights up after an AI agent edits this PR or the "
                "first review is captured."
            ),
        }
    return {
        "enabled": True,
        "configured": True,
        "awaiting_data": False,
        "source_status": _pr_governance_source_status(provenance, resolved_change_id),
        **provenance,
    }


def _pr_governance_source_status(provenance: dict[str, Any] | None, change_id: str) -> list[dict[str, str]]:
    """Explain which data sources joined for one PR/change governance card."""

    if not provenance:
        return [
            {"key": "github_prs", "label": "GitHub PRs", "status": "unknown", "detail": f"Selected {change_id}"},
            {
                "key": "ide_traces",
                "label": "IDE traces",
                "status": "missing",
                "detail": "No agent trace records joined",
            },
            {
                "key": "brain_provenance",
                "label": "Brain provenance",
                "status": "missing",
                "detail": "No provenance receipt",
            },
            {
                "key": "compliance_evidence",
                "label": "Compliance evidence",
                "status": "missing",
                "detail": "No policy/evidence records",
            },
            {"key": "human_review", "label": "Human review", "status": "missing", "detail": "No reviewer records"},
            {
                "key": "deployment_events",
                "label": "Deployment events",
                "status": "missing",
                "detail": "No deployment records",
            },
        ]

    change = provenance.get("change") or {}
    provenance_atoms = provenance.get("provenance_atoms") or []
    policies = provenance.get("policies_applied") or []
    reviewers = provenance.get("human_reviewers") or []
    deployments = (
        provenance.get("deployments")
        or provenance.get("deployment_events")
        or (provenance.get("outcome_strip") or {}).get("deploys")
        or []
    )
    chain_hash = provenance.get("chain_hash")
    pr_number = change.get("pr_number") or provenance.get("pr_number")
    repo = change.get("repo") or change.get("repo_name") or provenance.get("repo") or provenance.get("repo_name")

    return [
        {
            "key": "github_prs",
            "label": "GitHub PRs",
            "status": "ok" if pr_number or repo else "unknown",
            "detail": f"{repo or 'repo unknown'}{f' #{pr_number}' if pr_number else ''}",
        },
        {
            "key": "ide_traces",
            "label": "IDE traces",
            "status": "ok" if provenance_atoms else "missing",
            "detail": f"{len(provenance_atoms)} agent action(s)",
        },
        {
            "key": "brain_provenance",
            "label": "Brain provenance",
            "status": "ok" if chain_hash or provenance_atoms else "missing",
            "detail": "Receipt linked" if chain_hash else "No receipt hash",
        },
        {
            "key": "compliance_evidence",
            "label": "Compliance evidence",
            "status": "ok" if policies else "missing",
            "detail": f"{len(policies)} policy/evidence record(s)",
        },
        {
            "key": "human_review",
            "label": "Human review",
            "status": "ok" if reviewers else "missing",
            "detail": f"{len(reviewers)} reviewer(s)",
        },
        {
            "key": "deployment_events",
            "label": "Deployment events",
            "status": "ok" if deployments else "missing",
            "detail": f"{len(deployments)} deployment event(s)",
        },
    ]


@router.get(
    "/compliance/by-developer",
    response_model=dict,
    summary="Developer or agent oversight posture for AI-assisted changes.",
    tags=["Metrics"],
)
async def get_compliance_by_developer(
    response: Response,
    user_id: str | None = Query(None),
    agent_id: str | None = Query(None),
    period_days: int = Query(30, ge=1, le=365),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _brain_flags is None or not _brain_flags.provenance or fetch_agent_lineage is None:
        return _compliance_disabled_payload()
    resolved_agent_id = agent_id or user_id
    if not resolved_agent_id:
        return {"enabled": True, "configured": False, "message": "Select a developer or agent to view oversight."}

    lineage = await fetch_agent_lineage(
        org_id=org_id,
        agent_id=resolved_agent_id,
        since=f"{period_days}d",
        jwt=user,
    )
    if lineage is None:
        return _compliance_disabled_payload()
    items = lineage.get("items") or []
    chain_hash = lineage.get("chain_hash")

    # Fallback: when Brain has no ProvenanceAtom lineage for the agent / user
    # yet (no IDE plugin or webhook ingestion has happened), derive an
    # oversight signal from the platform's own ``agent_traces`` table so the
    # widget can light up without waiting on full Brain ingestion.
    if not items:
        try:
            from datetime import datetime as _dt
            from datetime import timedelta as _td
            from datetime import timezone as _tz

            from database.models.governance_models import AgentTrace
            from database.session import SessionLocal

            since = _dt.now(_tz.utc) - _td(days=period_days)
            with SessionLocal() as db:
                q = db.query(AgentTrace).filter(
                    AgentTrace.org_id == org_id,
                    AgentTrace.created_at >= since.replace(tzinfo=None),
                )
                if user_id and user_id.isdigit():
                    q = q.filter(AgentTrace.user_id == int(user_id))
                elif agent_id:
                    q = q.filter(AgentTrace.agent_name == agent_id)
                trace_rows = q.order_by(AgentTrace.created_at.desc()).limit(250).all()
            if trace_rows:
                # Treat a trace as "human reviewed" when verdict is allow and a
                # human is in the loop (user_id is set); block/warn count as
                # unreviewed AI risk, mirroring the Brain oversight semantics.
                reviewed = sum(1 for t in trace_rows if t.verdict == "allow" and t.user_id)
                derived_items = [
                    {
                        "change_id": t.commit_sha,
                        "repo_name": t.repo_name,
                        "agents": [{"agent_id": t.agent_name}],
                        "human_review_count": 1 if (t.verdict == "allow" and t.user_id) else 0,
                        "event_time": t.created_at.isoformat() if t.created_at else None,
                    }
                    for t in trace_rows
                ]
                return {
                    "enabled": True,
                    "configured": True,
                    "awaiting_data": False,
                    "user_id": user_id,
                    "agent_id": resolved_agent_id,
                    "period_days": period_days,
                    "oversight_rate": (round(reviewed / len(trace_rows) * 100, 1) if trace_rows else 0),
                    "ai_change_count": len(trace_rows),
                    "items": derived_items,
                    "chain_hash": chain_hash,
                    "source": "agent_traces_fallback",
                }
        except Exception:
            # Fall through to awaiting_data so the widget shows the friendly
            # empty state instead of a 500.
            pass

        payload = _awaiting_data_payload()
        payload.update(
            {
                "configured": True,
                "user_id": user_id,
                "agent_id": resolved_agent_id,
                "period_days": period_days,
            }
        )
        return payload
    return {
        "enabled": True,
        "configured": True,
        "awaiting_data": False,
        "user_id": user_id,
        "agent_id": resolved_agent_id,
        "period_days": period_days,
        "oversight_rate": _oversight_rate(items),
        "ai_change_count": len(items),
        "items": items,
        "chain_hash": chain_hash,
    }


@router.get(
    "/compliance/by-team",
    response_model=dict,
    summary="Team-level agent oversight and review posture.",
    tags=["Metrics"],
)
async def get_compliance_by_team(
    response: Response,
    group_id: str | None = Query(None),
    period_days: int = Query(30, ge=1, le=365),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _brain_flags is None or not _brain_flags.provenance or fetch_agent_actions is None:
        return _compliance_disabled_payload()

    actions = await fetch_agent_actions(
        org_id=org_id,
        since=f"{period_days}d",
        human_review=None,
        limit=250,
        jwt=user,
    )
    if actions is None:
        return _compliance_disabled_payload()
    items = actions.get("items") or []
    if not items:
        payload = _awaiting_data_payload()
        payload.update(
            {
                "configured": True,
                "group_id": group_id,
                "period_days": period_days,
            }
        )
        return payload
    return {
        "enabled": True,
        "configured": True,
        "awaiting_data": False,
        "group_id": group_id,
        "period_days": period_days,
        "oversight_rate": _oversight_rate(items),
        "ai_change_count": len(items),
        "items": items,
        "chain_hash": actions.get("chain_hash"),
        "since": actions.get("since"),
    }


# ── Executive intelligence (governance/*) ───────────────────────


def _governance_intelligence_disabled() -> bool:
    """True when neither compliance nor provenance flag is enabled.

    Both flags feed the executive intelligence layer; if neither is on,
    the routes degrade to the ``enabled: false`` envelope so dashboards
    render the same disabled empty state as the existing compliance
    widgets.
    """
    if _brain_flags is None:
        return True
    return not (_brain_flags.compliance or _brain_flags.provenance)


@router.get(
    "/governance/trust-score",
    response_model=dict,
    summary="Composite AI Trust Score (coverage / oversight / verify / rollback).",
    tags=["Metrics"],
)
async def get_trust_score(
    response: Response,
    period_days: int = Query(30, ge=1, le=365),
    framework: str = Query("soc2"),
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _governance_intelligence_disabled():
        return _compliance_disabled_payload()

    coverage_payload = None
    if _brain_flags is not None and _brain_flags.compliance and compliance_coverage is not None:
        coverage_payload = await compliance_coverage(
            org_id=org_id,
            framework=framework,
            since=f"{period_days}d",
            jwt=user,
        )

    actions_payload = None
    if _brain_flags is not None and _brain_flags.provenance and fetch_agent_actions is not None:
        actions_payload = await fetch_agent_actions(
            org_id=org_id,
            since=f"{period_days}d",
            limit=250,
            jwt=user,
        )

    from services.governance.risk_scoring import compute_ai_trust_score

    result = compute_ai_trust_score(
        db=db,
        org_id=org_id,
        period_days=period_days,
        coverage_payload=coverage_payload,
        agent_actions_payload=actions_payload,
    )
    return {"enabled": True, **result}


@router.get(
    "/governance/agent-rollback-rate",
    response_model=dict,
    summary="Per-agent rollback rate over the period.",
    tags=["Metrics"],
)
async def get_agent_rollback_rate(
    response: Response,
    period_days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _governance_intelligence_disabled():
        return _compliance_disabled_payload()

    actions_payload = None
    if _brain_flags is not None and _brain_flags.provenance and fetch_agent_actions is not None:
        actions_payload = await fetch_agent_actions(
            org_id=org_id,
            since=f"{period_days}d",
            limit=250,
            jwt=user,
        )

    from services.governance.risk_scoring import compute_agent_rollback_rate

    result = compute_agent_rollback_rate(
        db=db,
        org_id=org_id,
        period_days=period_days,
        agent_actions_payload=actions_payload,
    )
    return {"enabled": True, **result}


@router.get(
    "/governance/risk-heatmap",
    response_model=dict,
    summary="Repo × agent governance risk heatmap.",
    tags=["Metrics"],
)
async def get_risk_heatmap(
    response: Response,
    period_days: int = Query(30, ge=1, le=365),
    framework: str = Query("soc2"),
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _governance_intelligence_disabled():
        return _compliance_disabled_payload()

    coverage_payload = None
    if _brain_flags is not None and _brain_flags.compliance and compliance_gaps_detail is not None:
        coverage_payload = await compliance_gaps_detail(
            org_id=org_id,
            framework=framework,
            since=f"{period_days}d",
            jwt=user,
        )

    actions_payload = None
    if _brain_flags is not None and _brain_flags.provenance and fetch_agent_actions is not None:
        actions_payload = await fetch_agent_actions(
            org_id=org_id,
            since=f"{period_days}d",
            limit=250,
            jwt=user,
        )

    from services.governance.risk_scoring import compute_risk_heatmap

    result = compute_risk_heatmap(
        db=db,
        org_id=org_id,
        period_days=period_days,
        coverage_payload=coverage_payload,
        agent_actions_payload=actions_payload,
    )
    return {"enabled": True, **result}


@router.get(
    "/governance/policy-violations",
    response_model=dict,
    summary="Daily policy violations (block/warn) over the period.",
    tags=["Metrics"],
)
def get_policy_violations(
    response: Response,
    period_days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _governance_intelligence_disabled():
        return _compliance_disabled_payload()
    from services.governance.risk_scoring import compute_policy_violations_trend

    result = compute_policy_violations_trend(
        db=db,
        org_id=org_id,
        period_days=period_days,
    )
    return {"enabled": True, **result}


@router.get(
    "/governance/deployment-outcomes",
    response_model=dict,
    summary="Deployment outcomes for AI-authored changes in the period.",
    tags=["Metrics"],
)
def get_deployment_outcomes(
    response: Response,
    period_days: int = Query(30, ge=1, le=365),
    limit: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    _ctx=_metrics_read,
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _governance_intelligence_disabled():
        return _compliance_disabled_payload()
    from services.governance.risk_scoring import compute_deployment_outcomes

    result = compute_deployment_outcomes(
        db=db,
        org_id=org_id,
        period_days=period_days,
        limit=limit,
    )
    return {"enabled": True, **result}


@router.get(
    "/governance/verification/{change_id}",
    response_model=dict,
    summary="Latest advisory verification record for a change.",
    tags=["Metrics"],
)
def get_verification_for_change(
    change_id: str,
    response: Response,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    _ctx=_metrics_read,
    _repo: dict = Depends(require_repo_access(change_param="change_id")),
) -> dict[str, Any]:
    _cache_compliance_response(response)
    if _governance_intelligence_disabled():
        return _compliance_disabled_payload()
    from services.governance.risk_scoring import compute_verification_for_change

    result = compute_verification_for_change(
        db=db,
        org_id=org_id,
        change_id=change_id,
    )
    return {"enabled": True, **result}


# ── POST: Attribution Ingestion (existing) ───────────────────────


_metrics_write = Depends(require_org_permission("metrics", "write"))


@router.post(
    "/agent-trace",
    response_model=AgentTraceReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest line-level AI attribution.",
    tags=["Metrics"],
)
def ingest_agent_trace(
    payload: AgentTraceReport,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user_id: Optional[int] = Depends(_get_user_id),
    _ctx=_metrics_write,
    _repo: dict = Depends(require_repo_access(body_key="repo_name")),
) -> AgentTraceReportResponse:
    """Bulk-insert CodeAttribution rows."""
    try:
        inserted = ingest_attribution(
            db=db,
            org_id=org_id,
            user_id=user_id,
            conversation_id=payload.conversation_id,
            repo_name=payload.repo_name,
            commit_sha=payload.commit_sha,
            pr_number=payload.pr_number,
            files=[f.model_dump() for f in payload.files],
        )
        db.commit()
    except AttributionValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        _logger.error(
            "ingest_agent_trace: org=%s conv=%s err=%s",
            org_id,
            payload.conversation_id,
            exc,
        )
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist attribution data.",
        ) from exc

    _logger.info(
        "ingest_agent_trace: org=%s conv=%s n=%s",
        org_id,
        payload.conversation_id,
        inserted,
    )
    return AgentTraceReportResponse(
        ok=True,
        inserted=inserted,
        conversation_id=payload.conversation_id,
    )


# ── GET: Engineering Metrics (full dashboard) ────────────────────


@router.get(
    "/engineering",
    response_model=EngineeringMetricsResponse,
    summary="Full engineering metrics dashboard.",
    tags=["Metrics"],
)
def get_engineering_metrics(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
    no_cache: bool = Query(False, description="Force recompute, bypass Redis cache."),
    group_by: Optional[str] = Query("model", description="Dimension for spend breakdown: model | feature | user"),
) -> EngineeringMetricsResponse:
    from services.metrics import engineering_metrics as em

    ps, pe = period

    # ── Redis cache read (avoids Postgres on every dashboard load) ──────────
    if not no_cache:
        from services.cache.metrics_cache import read_all_categories, write_all_categories

        cached = read_all_categories(org_id, ps, pe)
        if cached is not None:
            _logger.debug(
                "get_engineering_metrics: cache HIT org=%s period=%s..%s",
                org_id,
                ps,
                pe,
            )
            return EngineeringMetricsResponse(
                impact=cached.get("impact_insights", {}),
                workflow=cached.get("workflow_insights", {}),
                spend=cached.get("spend_insights", {}),
                task_usage=cached.get("task_usage", {}),
                acceptance=cached.get("acceptance_rate", {}),
                review_time=cached.get("review_time", {}),
                defect_rate=cached.get("defect_rate", {}),
                code_turnover=cached.get("code_turnover", {}),
                feature_velocity=cached.get("feature_velocity", {}),
                lead_time=cached.get("lead_time", {}),
                cost_per_feature=cached.get("cost_per_feature", {}),
                pre_pr=cached.get("pre_pr_metrics", {}),
                post_pr=cached.get("post_pr_metrics", {}),
                period_start=ps,
                period_end=pe,
            )

    # ── Cache miss: compute from Postgres, write back to Redis ──────────────
    _logger.debug(
        "get_engineering_metrics: cache MISS org=%s period=%s..%s — computing",
        org_id,
        ps,
        pe,
    )
    categories = {
        "impact_insights": em.compute_impact_insights(db, org_id, ps, pe),
        "workflow_insights": em.compute_workflow_insights(db, org_id, ps, pe),
        "spend_insights": em.compute_spend_insights(db, org_id, ps, pe, group_by=group_by or "model"),
        "task_usage": em.compute_task_usage(db, org_id, ps, pe),
        "acceptance_rate": em.compute_acceptance_rate(db, org_id, ps, pe),
        "review_time": em.compute_review_time(db, org_id, ps, pe),
        "defect_rate": em.compute_defect_rate(db, org_id, ps, pe),
        "code_turnover": em.compute_code_turnover(db, org_id, ps, pe),
        "feature_velocity": em.compute_feature_velocity(db, org_id, ps, pe),
        "lead_time": em.compute_lead_time(db, org_id, ps, pe),
        "cost_per_feature": em.compute_cost_per_feature(db, org_id, ps, pe),
        "pre_pr_metrics": em.compute_pre_pr_metrics(db, org_id, ps, pe),
        "post_pr_metrics": em.compute_post_pr_metrics(db, org_id, ps, pe),
    }

    # Write computed result to Redis so next call is served from cache
    try:
        from services.cache.metrics_cache import write_all_categories

        write_all_categories(org_id, ps, pe, categories)
    except Exception as cache_exc:
        _logger.warning("get_engineering_metrics: cache write failed: %s", cache_exc)

    return EngineeringMetricsResponse(
        impact=categories["impact_insights"],
        workflow=categories["workflow_insights"],
        spend=categories["spend_insights"],
        task_usage=categories["task_usage"],
        acceptance=categories["acceptance_rate"],
        review_time=categories["review_time"],
        defect_rate=categories["defect_rate"],
        code_turnover=categories["code_turnover"],
        feature_velocity=categories["feature_velocity"],
        lead_time=categories["lead_time"],
        cost_per_feature=categories["cost_per_feature"],
        pre_pr=categories["pre_pr_metrics"],
        post_pr=categories["post_pr_metrics"],
        period_start=ps,
        period_end=pe,
    )


# ── GET: Spend Time-Series ───────────────────────────────────────


@router.get(
    "/spend-series",
    response_model=SpendTimeSeriesResponse,
    summary="Daily AI spend time-series for trend charts.",
    tags=["Metrics"],
)
def get_spend_series(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
) -> SpendTimeSeriesResponse:
    from services.metrics import engineering_metrics as em

    ps, pe = period
    result = em.compute_spend_time_series(db, org_id, ps, pe)
    return SpendTimeSeriesResponse(
        buckets=result["buckets"],
        total_cost_usd=result["total_cost_usd"],
    )


# ── GET: Waste Report ────────────────────────────────────────────


@router.get(
    "/waste-report",
    response_model=WasteReportResponse,
    summary="Waste detection scan results.",
    tags=["Metrics"],
)
def get_waste_report(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
) -> WasteReportResponse:
    from services.metrics.waste_detection import run_waste_scan

    ps, pe = period
    patterns = run_waste_scan(db, org_id, ps, pe)
    total = sum(p.estimated_waste_usd for p in patterns)
    return WasteReportResponse(
        patterns=[p.to_dict() for p in patterns],
        total_estimated_waste_usd=round(total, 4),
        scan_period_start=ps,
        scan_period_end=pe,
    )


# ── GET: Developer List (auto-discovery) ────────────────────────


@router.get(
    "/developers",
    summary="List all org developers with activity stats.",
    tags=["Metrics"],
)
def list_developers(
    search: Optional[str] = Query(None, description="Filter by name or email"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
):
    """Return all active org members who have AI activity, sorted by trace count.

    No user ID required — auto-discovers all developers. Supports name/email search.
    Used by Developer Spotlight widget and entity search select.
    """
    from sqlalchemy import case as sa_case
    from sqlalchemy import or_

    from database.models.organization_models import OrgMember
    from database.models.user_models import User

    ps, pe = period

    # Build member query with SQL-side search (no post-filter in Python)
    member_query = (
        db.query(OrgMember)
        .join(User, User.id == OrgMember.user_id)
        .filter(
            OrgMember.organization_id == org_id,
            OrgMember.is_active.is_(True),
        )
    )
    if search:
        member_query = member_query.filter(
            or_(
                User.user_name.ilike(f"%{search}%"),
                User.email.ilike(f"%{search}%"),
            )
        )
    members = member_query.all()

    if not members:
        return {"developers": [], "total": 0}

    member_user_ids = [m.user_id for m in members if m.user_id]

    # Single aggregation query combining trace_count + cost + accepted_count
    trace_rows = (
        db.query(
            AgentTrace.user_id,
            func.count(AgentTrace.id).label("trace_count"),
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0).label("total_cost"),
            func.count(sa_case((AgentTrace.generation_outcome.in_(("accepted", "completed")), 1))).label(
                "accepted_count"
            ),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(ps, pe),
            AgentTrace.user_id.in_(member_user_ids),
        )
        .group_by(AgentTrace.user_id)
        .all()
    )
    stats_by_user: dict[int, tuple] = {
        r.user_id: (r.trace_count or 0, float(r.total_cost or 0), r.accepted_count or 0) for r in trace_rows
    }

    result = []
    for m in members:
        uid = m.user_id
        tc, cost, acc = stats_by_user.get(uid, (0, 0.0, 0))
        result.append(
            {
                "user_id": uid,
                "name": m.user.user_name,
                "email": m.user.email,
                "avatar_url": m.user.avatar_url,
                "role": m.role,
                "trace_count": tc,
                "total_spend_usd": round(cost, 4),
                "acceptance_rate": round(acc / tc, 3) if tc > 0 else 0.0,
            }
        )

    # Sort by trace_count desc, then name; apply limit in Python after sort
    result.sort(key=lambda x: (-x["trace_count"], (x["name"] or "").lower()))
    total = len(result)
    return {"developers": result[:limit], "total": total}


# ── GET: Team List (auto-discovery) ─────────────────────────────


@router.get(
    "/teams",
    summary="List all org teams with member counts.",
    tags=["Metrics"],
)
def list_teams(
    search: Optional[str] = Query(None, description="Filter by team name"),
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
):
    """Return all org groups/teams with member count and basic stats.

    Uses 3 queries total regardless of team count (was O(teams×2) before).
    """
    from collections import defaultdict

    from sqlalchemy import or_

    from database.models.organization_models import OrgGroup, OrgGroupMember, OrgMember

    ps, pe = period

    # Query 1: fetch all groups for this org (with optional SQL-side name filter)
    group_query = db.query(OrgGroup).filter(OrgGroup.organization_id == org_id)
    if search:
        group_query = group_query.filter(
            or_(
                OrgGroup.name.ilike(f"%{search}%"),
                OrgGroup.display_name.ilike(f"%{search}%"),
            )
        )
    groups = group_query.order_by(OrgGroup.name).all()

    if not groups:
        return {"teams": [], "total": 0}

    group_ids = [g.id for g in groups]

    # Query 2: get all memberships for these groups in one join (no loop)
    membership_rows = (
        db.query(OrgGroupMember.group_id, OrgMember.user_id)
        .join(OrgMember, OrgMember.id == OrgGroupMember.member_id)
        .filter(
            OrgGroupMember.group_id.in_(group_ids),
            OrgMember.organization_id == org_id,
            OrgMember.user_id.isnot(None),
        )
        .all()
    )

    # Build group → user_ids map
    group_user_map: dict[int, list[int]] = defaultdict(list)
    for row in membership_rows:
        group_user_map[row.group_id].append(row.user_id)

    all_user_ids = list({uid for uids in group_user_map.values() for uid in uids})

    # Query 3: count traces per user for the period (one aggregation, no loop)
    user_trace_counts: dict[int, int] = {}
    if all_user_ids:
        tc_rows = (
            db.query(
                AgentTrace.user_id,
                func.count(AgentTrace.id).label("cnt"),
            )
            .filter(
                AgentTrace.org_id == org_id,
                AgentTrace.created_at.between(ps, pe),
                AgentTrace.user_id.in_(all_user_ids),
            )
            .group_by(AgentTrace.user_id)
            .all()
        )
        user_trace_counts = {r.user_id: r.cnt for r in tc_rows}

    result = []
    for g in groups:
        uids = group_user_map.get(g.id, [])
        tc = sum(user_trace_counts.get(uid, 0) for uid in uids)
        result.append(
            {
                "id": g.id,
                "name": g.name,
                "display_name": g.display_name or g.name,
                "group_type": g.group_type,
                "member_count": len(uids),
                "trace_count": tc,
            }
        )

    result.sort(key=lambda x: (-x["trace_count"], x["name"].lower()))
    return {"teams": result, "total": len(result)}


# ── GET: Developer Metrics ───────────────────────────────────────


@router.get(
    "/developer/{user_id}",
    response_model=DeveloperMetricsResponse,
    summary="Individual developer metrics.",
    tags=["Metrics"],
)
def get_developer_metrics(
    user_id: int,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
) -> DeveloperMetricsResponse:
    from sqlalchemy import case as sa_case

    ps, pe = period

    trace_filters = [
        AgentTrace.org_id == org_id,
        AgentTrace.user_id == user_id,
        AgentTrace.created_at.between(ps, pe),
    ]

    # Query 1: all scalar aggregates in one SQL pass (no row materialization)
    agg = (
        db.query(
            func.count(AgentTrace.id).label("total"),
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0).label("cost"),
            func.count(sa_case((AgentTrace.generation_outcome.in_(("accepted", "completed")), 1))).label("accepted"),
            func.count(sa_case((AgentTrace.generation_outcome.isnot(None), 1))).label("outcome_total"),
            func.count(sa_case((AgentTrace.retry_of_trace_id.isnot(None), 1))).label("retries"),
            func.avg(AgentTrace.context_usage_pct).label("avg_ctx"),
        )
        .filter(*trace_filters)
        .one()
    )

    # Query 2: session count
    sessions = (
        db.query(func.count(DevSession.id))
        .filter(
            DevSession.org_id == org_id,
            DevSession.user_id == user_id,
            DevSession.started_at.between(ps, pe),
        )
        .scalar()
        or 0
    )

    # Query 3: intent distribution via GROUP BY
    intent_rows = (
        db.query(AgentTrace.prompt_intent, func.count(AgentTrace.id).label("cnt"))
        .filter(*trace_filters, AgentTrace.prompt_intent.isnot(None))
        .group_by(AgentTrace.prompt_intent)
        .all()
    )
    intent_dist = {r.prompt_intent: r.cnt for r in intent_rows}

    # Query 4: model usage via GROUP BY
    model_rows = (
        db.query(AgentTrace.model_id, func.count(AgentTrace.id).label("cnt"))
        .filter(*trace_filters, AgentTrace.model_id.isnot(None))
        .group_by(AgentTrace.model_id)
        .all()
    )
    model_usage = {r.model_id: r.cnt for r in model_rows}

    total = agg.total or 0
    outcome_total = agg.outcome_total or 1
    return DeveloperMetricsResponse(
        user_id=user_id,
        trace_count=total,
        total_spend_usd=round(float(agg.cost), 4),
        session_count=sessions,
        acceptance_rate=round(agg.accepted / outcome_total, 3),
        retry_rate=round((agg.retries / total) if total else 0, 3),
        intent_distribution=intent_dist,
        model_usage=model_usage,
        avg_context_usage_pct=(round(float(agg.avg_ctx), 1) if agg.avg_ctx is not None else None),
    )


# ── GET: Team / Group Metrics ────────────────────────────────────


@router.get(
    "/team/_all",
    response_model=TeamMetricsResponse,
    summary="Org-wide aggregated team metrics.",
    tags=["Metrics"],
)
def get_org_team_metrics(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
) -> TeamMetricsResponse:
    """Return org-wide aggregated AI metrics (all members combined).

    Used by the Team Summary widget when no specific team is configured.
    """
    from sqlalchemy import case as sa_case

    ps, pe = period

    # Query 1: all scalar aggregates in a single SQL pass (no row materialization)
    agg = (
        db.query(
            func.count(AgentTrace.id).label("total"),
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0).label("cost"),
            func.count(sa_case((AgentTrace.generation_outcome.in_(("accepted", "completed")), 1))).label("accepted"),
            func.count(sa_case((AgentTrace.generation_outcome.isnot(None), 1))).label("outcome_total"),
            func.count(func.distinct(AgentTrace.user_id)).label("member_count"),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(ps, pe),
        )
        .one()
    )

    # Query 2: top 5 models via GROUP BY (bounded result set)
    model_rows = (
        db.query(AgentTrace.model_id, func.count(AgentTrace.id).label("cnt"))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(ps, pe),
            AgentTrace.model_id.isnot(None),
        )
        .group_by(AgentTrace.model_id)
        .order_by(func.count(AgentTrace.id).desc())
        .limit(5)
        .all()
    )
    top_models = [{"model": r.model_id, "count": r.cnt} for r in model_rows]

    outcome_total = agg.outcome_total or 1
    return TeamMetricsResponse(
        team_id=0,
        member_count=agg.member_count,
        total_traces=agg.total,
        total_spend_usd=round(float(agg.cost), 4),
        avg_acceptance_rate=round(agg.accepted / outcome_total, 3),
        top_models=top_models,
    )


@router.get(
    "/team/{team_id}",
    response_model=TeamMetricsResponse,
    summary="Team / group metrics.",
    tags=["Metrics"],
)
def get_team_metrics(
    team_id: str,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
) -> TeamMetricsResponse:
    """Return aggregated AI metrics for a specific team/group."""
    from database.models.organization_models import OrgGroupMember, OrgMember

    ps, pe = period

    # Resolve group members by joining OrgGroupMember → OrgMember
    try:
        group_id_int = int(team_id)
    except (ValueError, TypeError):
        group_id_int = None

    user_ids: list[int] = []
    if group_id_int is not None:
        rows = (
            db.query(OrgMember.user_id)
            .join(OrgGroupMember, OrgGroupMember.member_id == OrgMember.id)
            .filter(
                OrgMember.organization_id == org_id,  # BUG FIX: was org_id
                OrgGroupMember.group_id == group_id_int,
                OrgMember.user_id.isnot(None),
            )
            .all()
        )
        user_ids = [r.user_id for r in rows]

    from sqlalchemy import case as sa_case

    base_filters = [
        AgentTrace.org_id == org_id,
        AgentTrace.created_at.between(ps, pe),
    ]
    if user_ids:
        base_filters.append(AgentTrace.user_id.in_(user_ids))

    # Query 1: all scalar aggregates in one SQL pass
    agg = (
        db.query(
            func.count(AgentTrace.id).label("total"),
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0).label("cost"),
            func.count(sa_case((AgentTrace.generation_outcome.in_(("accepted", "completed")), 1))).label("accepted"),
            func.count(sa_case((AgentTrace.generation_outcome.isnot(None), 1))).label("outcome_total"),
            func.count(func.distinct(AgentTrace.user_id)).label("member_count"),
        )
        .filter(*base_filters)
        .one()
    )

    # Query 2: top 5 models (bounded)
    model_rows = (
        db.query(AgentTrace.model_id, func.count(AgentTrace.id).label("cnt"))
        .filter(*base_filters, AgentTrace.model_id.isnot(None))
        .group_by(AgentTrace.model_id)
        .order_by(func.count(AgentTrace.id).desc())
        .limit(5)
        .all()
    )
    top_models = [{"model": r.model_id, "count": r.cnt} for r in model_rows]

    outcome_total = agg.outcome_total or 1
    return TeamMetricsResponse(
        team_id=group_id_int or 0,
        member_count=agg.member_count,
        total_traces=agg.total,
        total_spend_usd=round(float(agg.cost), 4),
        avg_acceptance_rate=round(agg.accepted / outcome_total, 3),
        top_models=top_models,
    )


# ── GET: Feature Detail ─────────────────────────────────────────


@router.get(
    "/feature/{feature_tag}",
    response_model=FeatureDetailResponse,
    summary="Feature-level metrics.",
    tags=["Metrics"],
)
def get_feature_metrics(
    feature_tag: str,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
) -> FeatureDetailResponse:

    ps, pe = period

    trace_filters = [
        AgentTrace.org_id == org_id,
        AgentTrace.feature_tag == feature_tag,
        AgentTrace.created_at.between(ps, pe),
    ]

    # Query 1: scalar aggregates in one SQL pass
    agg = (
        db.query(
            func.count(AgentTrace.id).label("total"),
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0).label("cost"),
            func.count(func.distinct(AgentTrace.conversation_id)).label("convos"),
            func.count(func.distinct(AgentTrace.user_id)).label("users"),
        )
        .filter(*trace_filters)
        .one()
    )

    # Query 2: intent distribution via GROUP BY
    intent_rows = (
        db.query(AgentTrace.prompt_intent, func.count(AgentTrace.id).label("cnt"))
        .filter(*trace_filters, AgentTrace.prompt_intent.isnot(None))
        .group_by(AgentTrace.prompt_intent)
        .all()
    )
    intent_dist = {r.prompt_intent: r.cnt for r in intent_rows}

    lineage_data = None
    try:
        from services.metrics.pr_lineage_service import (
            compute_total_feature_cost,
            get_feature_lineage_chain,
        )

        chain = get_feature_lineage_chain(
            db,
            org_id,
            feature_tag,
        )
        total_cost = compute_total_feature_cost(
            db,
            org_id,
            feature_tag,
        )
        if chain:
            lineage_data = PRLineageChainResponse(
                feature_tag=feature_tag,
                links=chain,
                total_cost=total_cost,
            )
    except Exception as exc:
        _logger.warning(
            "feature lineage failed: %s %s",
            feature_tag,
            exc,
        )

    return FeatureDetailResponse(
        feature_tag=feature_tag,
        trace_count=agg.total,
        total_cost_usd=round(float(agg.cost), 4),
        session_count=agg.convos,
        user_count=agg.users,
        intent_distribution=intent_dist,
        lineage=lineage_data,
    )


# ── GET: Session Detail ─────────────────────────────────────────


@router.get(
    "/session/{conversation_id}",
    summary="Single session metrics.",
    tags=["Metrics"],
)
def get_session_detail(
    conversation_id: str,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
):
    sess = (
        db.query(DevSession)
        .filter(
            DevSession.org_id == org_id,
            DevSession.conversation_id == conversation_id,
        )
        .first()
    )
    if not sess:
        raise HTTPException(
            status_code=404,
            detail="Session not found",
        )
    return {
        "conversation_id": sess.conversation_id,
        "started_at": sess.started_at,
        "ended_at": sess.ended_at,
        "status": sess.status,
        "trace_count": sess.total_traces,
        "total_cost_usd": float(sess.total_cost_usd),
        "total_input_tokens": sess.total_input_tokens,
        "total_output_tokens": sess.total_output_tokens,
        "composer_mode": sess.composer_mode,
        "is_background_agent": sess.is_background_agent,
        "dominant_intent": sess.dominant_intent,
        "work_category": sess.work_category,
    }


# ── GET: Code Attribution Summary ────────────────────────────────


@router.get(
    "/code-attribution",
    response_model=CodeAttributionResponse,
    summary="Code attribution summary.",
    tags=["Metrics"],
)
def get_code_attribution(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
) -> CodeAttributionResponse:
    from sqlalchemy import case as sa_case

    ps, pe = period

    base_filters = [
        CodeAttribution.org_id == org_id,
        CodeAttribution.created_at.between(ps, pe),
    ]

    # Query 1: all scalar counts in one SQL pass (was 4 separate queries)
    agg = (
        db.query(
            func.count(CodeAttribution.id).label("total"),
            func.count(sa_case((CodeAttribution.contributor_type == "ai", 1))).label("ai"),
            func.count(
                sa_case(
                    (
                        (CodeAttribution.contributor_type == "ai") & CodeAttribution.survival_30d.is_(True),
                        1,
                    )
                )
            ).label("survived_30"),
        )
        .filter(*base_filters)
        .one()
    )
    total = agg.total or 0
    ai = agg.ai or 0
    survived_30 = agg.survived_30 or 0

    # Query 2: per-repo breakdown (bounded to top 50 repos to prevent unbounded response)
    by_repo = dict(
        db.query(
            CodeAttribution.repo_name,
            func.count(CodeAttribution.id),
        )
        .filter(*base_filters, CodeAttribution.repo_name.isnot(None))
        .group_by(CodeAttribution.repo_name)
        .order_by(func.count(CodeAttribution.id).desc())
        .limit(50)
        .all()
    )

    return CodeAttributionResponse(
        total_attributions=total,
        ai_attributions=ai,
        human_attributions=total - ai,
        ai_ratio=round((ai / total) if total else 0, 3),
        by_repo=by_repo,
        survival_rates={
            "30d": round(
                (survived_30 / ai) if ai else 0,
                3,
            ),
        },
    )


# ── GET: Lead Time ───────────────────────────────────────────────


@router.get(
    "/lead-time",
    response_model=LeadTimeResponse,
    summary="DORA lead-time metric.",
    tags=["Metrics"],
)
def get_lead_time(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
) -> LeadTimeResponse:
    from services.metrics.engineering_metrics import (
        compute_lead_time,
    )

    ps, pe = period
    return compute_lead_time(db, org_id, ps, pe)


# ── GET: Pre-PR Metrics ─────────────────────────────────────────


@router.get(
    "/pre-pr",
    response_model=PrePRMetricsResponse,
    summary="Pre-PR development phase metrics.",
    tags=["Metrics"],
)
def get_pre_pr_metrics(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
    branch: Optional[str] = Query(None),
    feature_tag: Optional[str] = Query(None),
) -> PrePRMetricsResponse:
    from services.metrics.engineering_metrics import (
        compute_pre_pr_metrics,
    )

    ps, pe = period
    return compute_pre_pr_metrics(
        db,
        org_id,
        ps,
        pe,
        branch,
        feature_tag,
    )


# ── GET: Post-PR Metrics ────────────────────────────────────────


@router.get(
    "/post-pr",
    response_model=PostPRMetricsResponse,
    summary="Post-PR review/shipping phase metrics.",
    tags=["Metrics"],
)
def get_post_pr_metrics(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
    branch: Optional[str] = Query(None),
    pr_number: Optional[int] = Query(None),
) -> PostPRMetricsResponse:
    from services.metrics.engineering_metrics import (
        compute_post_pr_metrics,
    )

    ps, pe = period
    return compute_post_pr_metrics(
        db,
        org_id,
        ps,
        pe,
        branch,
        pr_number,
    )


# ── GET: PR Lifecycle ────────────────────────────────────────────


@router.get(
    "/pr-lifecycle/{pr_number}",
    response_model=PRLifecycleResponse,
    summary="Full PR lifecycle (pre vs post).",
    tags=["Metrics"],
)
def get_pr_lifecycle(
    pr_number: int,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period: tuple = Depends(_period),
) -> PRLifecycleResponse:
    from services.metrics.pr_lifecycle_metrics import (
        compute_pr_lifecycle,
    )

    ps, pe = period
    result = compute_pr_lifecycle(
        db,
        org_id,
        pr_number,
        ps,
        pe,
    )
    if not result:
        raise HTTPException(
            status_code=404,
            detail=f"No PR found for #{pr_number}",
        )
    return result


# ── GET: Recent PRs (holistic overview) — must be before /{pr_number} ──


@router.get(
    "/pr-lineage/recent",
    summary="Recent PRs with lineage data for holistic overview.",
    tags=["Metrics"],
)
def get_recent_prs(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
):
    """Return recent PRs for holistic PR overview (no pr_number required)."""
    from services.metrics.pr_lineage_service import (
        _pr_org_filter,
        _try_import_pr_model,
    )

    PRAnalysisRun = _try_import_pr_model()
    if PRAnalysisRun is None:
        return {"prs": []}

    rows = (
        db.query(PRAnalysisRun)
        .filter(_pr_org_filter(PRAnalysisRun, db, org_id))
        .order_by(PRAnalysisRun.created_at.desc())
        .limit(limit)
        .all()
    )

    return {
        "prs": [
            {
                "id": r.id,
                "pr_number": getattr(r, "pr_number", None),
                "title": getattr(r, "pr_title", None),  # use pr_title field
                "author": getattr(r, "pr_author", None),
                "repo": getattr(r, "repo_full_name", None),
                "branch": getattr(r, "source_branch", None),
                "was_reverted": getattr(r, "was_reverted", False),
                # analysis_status is internal — expose separately from PR VCS status
                "analysis_status": getattr(r, "status", None),
                "created_at": (r.created_at.isoformat() if r.created_at else None),
            }
            for r in rows
        ]
    }


# ── GET: PR Lineage — must be after /recent ──────────────────────


@router.get(
    "/pr-lineage/{pr_number}",
    summary="PR lineage — fix chain and descendants.",
    tags=["Metrics"],
)
def get_pr_lineage(
    pr_number: int,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
):
    from services.metrics.pr_lineage_service import (
        _pr_org_filter,
        _try_import_pr_model,
        get_pr_descendants,
    )

    PRAnalysisRun = _try_import_pr_model()
    pr = (
        db.query(PRAnalysisRun)
        .filter(
            _pr_org_filter(PRAnalysisRun, db, org_id),
            PRAnalysisRun.pr_number == pr_number,
        )
        .first()
    )
    if not pr:
        raise HTTPException(
            status_code=404,
            detail=f"No PR found for #{pr_number}",
        )

    descendants = get_pr_descendants(db, org_id, pr.id)
    return {"pr_number": pr_number, "descendants": descendants}


# ── GET: Feature Lineage Chain ───────────────────────────────────


@router.get(
    "/feature/{feature_tag}/lineage",
    response_model=PRLineageChainResponse,
    summary="Feature lineage chain — all fix/enhancement PRs.",
    tags=["Metrics"],
)
def get_feature_lineage(
    feature_tag: str,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
) -> PRLineageChainResponse:
    from services.metrics.pr_lineage_service import (
        compute_total_feature_cost,
        get_feature_lineage_chain,
    )

    chain = get_feature_lineage_chain(
        db,
        org_id,
        feature_tag,
    )
    total_cost = compute_total_feature_cost(
        db,
        org_id,
        feature_tag,
    )

    return PRLineageChainResponse(
        feature_tag=feature_tag,
        links=chain,
        total_cost=total_cost,
    )


# ── Phase 3: Dashboard Views (dynamic view categories) ────────────


def _view_to_response(view: DashboardView) -> DashboardViewResponse:
    return DashboardViewResponse(
        id=view.id,
        org_id=view.org_id,
        owner_user_id=view.owner_user_id,
        slug=view.slug,
        label=view.label,
        icon=view.icon,
        scope=view.scope,
        sort_order=view.sort_order,
        template_key=view.template_key,
        visibility_json=view.visibility_json,
        created_by=view.created_by,
        dashboard_key=f"view_{view.id}",
        created_at=view.created_at,
        updated_at=view.updated_at,
    )


def _user_can_see_org_view(view: DashboardView, user_id: Optional[int], user_role: Optional[str]) -> bool:
    """Check if user is allowed to see an org-scoped view based on visibility_json."""
    if not view.visibility_json:
        return True
    allowed_roles = view.visibility_json.get("roles", [])
    member_ids = view.visibility_json.get("member_ids", [])
    # Empty lists = visible to all
    if not allowed_roles and not member_ids:
        return True
    if user_role and user_role in allowed_roles:
        return True
    if user_id and user_id in member_ids:
        return True
    return False


@router.get(
    "/dashboard/views",
    response_model=DashboardViewsListResponse,
    summary="List all dashboard views visible to the current user.",
    tags=["Dashboard"],
)
def list_dashboard_views(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user_id: Optional[int] = Depends(_get_user_id),
    user: dict = Depends(get_current_user),
) -> DashboardViewsListResponse:
    """Return org-scoped views (filtered by role visibility) and the user's personal views.

    On first call for an org (zero org views), auto-seeds default org views.
    Once any org view exists, seeding is skipped so deletions are respected.
    """
    from services.metrics.dashboard_defaults import seed_default_views

    try:
        seed_default_views(db, org_id, user_id)
        db.commit()
    except Exception as exc:
        db.rollback()
        _logger.warning("seed_default_views failed for org %s: %s", org_id, exc)

    # Fetch org views
    org_views_raw = (
        db.query(DashboardView)
        .filter(DashboardView.org_id == org_id, DashboardView.scope == "org")
        .order_by(DashboardView.sort_order, DashboardView.id)
        .all()
    )

    user_role = user.get("org_role") or user.get("orgRole") or user.get("role") or ""
    org_views = [_view_to_response(v) for v in org_views_raw if _user_can_see_org_view(v, user_id, user_role)]

    # Fetch personal views
    personal_views = []
    if user_id:
        personal_views_raw = (
            db.query(DashboardView)
            .filter(
                DashboardView.org_id == org_id,
                DashboardView.scope == "personal",
                DashboardView.owner_user_id == user_id,
            )
            .order_by(DashboardView.sort_order, DashboardView.id)
            .all()
        )
        personal_views = [_view_to_response(v) for v in personal_views_raw]

    return DashboardViewsListResponse(
        org_views=org_views,
        personal_views=personal_views,
        total=len(org_views) + len(personal_views),
    )


@router.post(
    "/dashboard/views",
    response_model=DashboardViewResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new dashboard view.",
    tags=["Dashboard"],
)
def create_dashboard_view(
    body: DashboardViewCreateRequest,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user_id: Optional[int] = Depends(_get_user_id),
    user: dict = Depends(get_current_user),
) -> DashboardViewResponse:
    """Create a new view. Org-scoped views require admin/owner role."""
    from services.metrics.dashboard_defaults import _slugify, get_template

    if user_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Authentication required.")

    user_role = user.get("org_role") or user.get("orgRole") or user.get("role") or ""
    if body.scope == "org" and user_role not in ("owner", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only org owners and admins can create org-wide views.",
        )

    slug = _slugify(body.label)
    owner_id = None if body.scope == "org" else user_id

    # Count existing to set sort_order
    existing_count = (
        db.query(func.count(DashboardView.id))
        .filter(DashboardView.org_id == org_id, DashboardView.scope == body.scope)
        .scalar()
        or 0
    )

    view = DashboardView(
        org_id=org_id,
        owner_user_id=owner_id,
        slug=slug,
        label=body.label,
        icon=body.icon,
        scope=body.scope,
        sort_order=existing_count,
        template_key=body.template_key,
        visibility_json=(
            body.visibility.model_dump()
            if body.visibility
            else {"roles": ["owner", "admin", "manager", "developer", "viewer"], "member_ids": []}
        ),
        created_by=user_id,
    )
    db.add(view)

    try:
        db.commit()
        db.refresh(view)
    except Exception as exc:
        db.rollback()
        # Duplicate slug means the view already exists (e.g. double-click,
        # concurrent request, or page reload). Fetch and return it so the
        # caller is idempotent instead of seeing a 500 (CT-DEV-8V / CT-DEV-8W).
        from psycopg.errors import UniqueViolation

        if isinstance(exc.__cause__, UniqueViolation) or "UniqueViolation" in type(exc.__cause__).__name__:
            existing = (
                db.query(DashboardView)
                .filter(
                    DashboardView.org_id == org_id,
                    DashboardView.slug == slug,
                    DashboardView.owner_user_id == owner_id,
                )
                .first()
            )
            if existing:
                _logger.warning(
                    "create_dashboard_view: slug=%s already exists for org=%s user=%s, returning existing",
                    slug,
                    org_id,
                    user_id,
                )
                return DashboardViewResponse.model_validate(existing)
        _logger.error("create_dashboard_view: commit failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create view.",
        ) from exc

    # If a template_key is provided, seed the preferences for this view
    if body.template_key and body.template_key != "blank":
        template_data = get_template(body.template_key)
        pref = DashboardPreference(
            user_id=user_id,
            org_id=org_id,
            dashboard_key=f"view_{view.id}",
            layout_json=template_data.get("layout", []),
            widgets_json=template_data.get("widgets", []),
            groups_json=template_data.get("groups"),
            is_default=True,
        )
        db.add(pref)
        try:
            db.commit()
        except Exception:
            db.rollback()

    _logger.info("dashboard.view.created org=%s user=%s scope=%s label=%s", org_id, user_id, body.scope, body.label)
    return _view_to_response(view)


@router.put(
    "/dashboard/views/{view_id}",
    response_model=DashboardViewResponse,
    summary="Update a dashboard view (rename, reorder, visibility).",
    tags=["Dashboard"],
)
def update_dashboard_view(
    view_id: int,
    body: DashboardViewUpdateRequest,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user_id: Optional[int] = Depends(_get_user_id),
    user: dict = Depends(get_current_user),
) -> DashboardViewResponse:
    """Update label, icon, sort_order, or visibility of a view."""
    from services.metrics.dashboard_defaults import _slugify

    view = db.query(DashboardView).filter(DashboardView.id == view_id, DashboardView.org_id == org_id).first()
    if not view:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="View not found.")

    user_role = user.get("org_role") or user.get("orgRole") or user.get("role") or ""
    if view.scope == "org" and user_role not in ("owner", "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required to edit org views.")
    if view.scope == "personal" and view.owner_user_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot edit another user's view.")

    if body.label is not None:
        view.label = body.label
        view.slug = _slugify(body.label)
    if body.icon is not None:
        view.icon = body.icon
    if body.sort_order is not None:
        view.sort_order = body.sort_order
    if body.visibility is not None:
        view.visibility_json = body.visibility.model_dump()

    try:
        db.commit()
        db.refresh(view)
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to update view.") from exc

    return _view_to_response(view)


@router.delete(
    "/dashboard/views/{view_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a dashboard view and its associated preferences.",
    tags=["Dashboard"],
)
def delete_dashboard_view(
    view_id: int,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user_id: Optional[int] = Depends(_get_user_id),
    user: dict = Depends(get_current_user),
) -> None:
    """Delete view and cascade-delete associated dashboard_preferences rows."""
    view = db.query(DashboardView).filter(DashboardView.id == view_id, DashboardView.org_id == org_id).first()
    if not view:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="View not found.")

    user_role = user.get("org_role") or user.get("orgRole") or user.get("role") or ""
    if view.scope == "org" and user_role not in ("owner", "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required to delete org views.")
    if view.scope == "personal" and view.owner_user_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot delete another user's view.")

    # Cascade-delete preferences for this view
    dashboard_key = f"view_{view_id}"
    db.query(DashboardPreference).filter(
        DashboardPreference.org_id == org_id,
        DashboardPreference.dashboard_key == dashboard_key,
    ).delete()

    db.delete(view)
    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to delete view.") from exc


@router.get(
    "/dashboard/templates",
    response_model=SystemTemplatesResponse,
    summary="Return system templates available for seeding new views.",
    tags=["Dashboard"],
)
def get_dashboard_templates(
    org_id: int = Depends(_require_org_id),
) -> SystemTemplatesResponse:
    """Return the list of system templates (engineering, management, security, blank)."""
    from api.v1.schemas.metrics import SystemTemplateResponse
    from services.metrics.dashboard_defaults import SYSTEM_TEMPLATES

    return SystemTemplatesResponse(templates=[SystemTemplateResponse(**t) for t in SYSTEM_TEMPLATES])


# ── Phase 3: Dashboard Preferences ───────────────────────────────


@router.get(
    "/dashboard/preferences",
    response_model=DashboardPreferencesResponse,
    summary="Get user dashboard layout for a specific view.",
    tags=["Dashboard"],
)
def get_dashboard_preferences(
    dashboard_key: str = Query("engineering_metrics"),
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user_id: Optional[int] = Depends(_get_user_id),
) -> DashboardPreferencesResponse:
    """Return the user's saved layout for a view.

    Fallback chain:
    1. User's personal preferences row for this dashboard_key
    2. Template-seeded default (if view has template_key, return template layout with source='template')
    3. Blank layout
    """
    from services.metrics.dashboard_defaults import get_template

    if user_id is None:
        defaults = get_template("engineering")
        return DashboardPreferencesResponse(**defaults, source="template")

    pref = (
        db.query(DashboardPreference)
        .filter(
            DashboardPreference.user_id == user_id,
            DashboardPreference.org_id == org_id,
            DashboardPreference.dashboard_key == dashboard_key,
        )
        .first()
    )

    if pref:
        return DashboardPreferencesResponse(
            id=pref.id,
            dashboard_key=pref.dashboard_key,
            layout_json=pref.layout_json or [],
            widgets_json=pref.widgets_json or [],
            groups_json=pref.groups_json,
            persona=pref.persona,
            is_default=pref.is_default,
            source="personal",
            updated_at=pref.updated_at,
        )

    # If this is a view_{id} key, look up the view's template_key for fallback
    if dashboard_key.startswith("view_"):
        try:
            view_id = int(dashboard_key.split("_", 1)[1])
            view = db.query(DashboardView).filter(DashboardView.id == view_id, DashboardView.org_id == org_id).first()
            if view and view.template_key:
                defaults = get_template(view.template_key)
                return DashboardPreferencesResponse(
                    dashboard_key=dashboard_key,
                    layout_json=defaults.get("layout", []),
                    widgets_json=defaults.get("widgets", []),
                    groups_json=defaults.get("groups"),
                    source="template",
                    is_default=True,
                )
        except (ValueError, AttributeError):
            pass

    # Blank fallback
    return DashboardPreferencesResponse(
        dashboard_key=dashboard_key,
        layout_json=[],
        widgets_json=[],
        groups_json=[],
        source="blank",
        is_default=True,
    )


@router.put(
    "/dashboard/preferences",
    response_model=DashboardPreferencesResponse,
    summary="Save user dashboard layout, widgets, and groups.",
    tags=["Dashboard"],
)
def save_dashboard_preferences(
    body: DashboardPreferencesRequest,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user_id: Optional[int] = Depends(_get_user_id),
) -> DashboardPreferencesResponse:
    """Upsert the user's dashboard preferences (copy-on-write for template views)."""
    from datetime import datetime, timezone

    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User ID required to save dashboard preferences.",
        )

    pref = (
        db.query(DashboardPreference)
        .filter(
            DashboardPreference.user_id == user_id,
            DashboardPreference.org_id == org_id,
            DashboardPreference.dashboard_key == body.dashboard_key,
        )
        .first()
    )

    now = datetime.now(timezone.utc)

    if pref:
        pref.layout_json = body.layout_json
        pref.widgets_json = body.widgets_json
        pref.groups_json = body.groups_json
        pref.persona = body.persona or pref.persona
        pref.is_default = False
        pref.updated_at = now
    else:
        pref = DashboardPreference(
            user_id=user_id,
            org_id=org_id,
            dashboard_key=body.dashboard_key,
            layout_json=body.layout_json,
            widgets_json=body.widgets_json,
            groups_json=body.groups_json,
            persona=body.persona,
            is_default=False,
            updated_at=now,
        )
        db.add(pref)

    try:
        db.commit()
        db.refresh(pref)
    except Exception as exc:
        db.rollback()
        _logger.error("save_dashboard_preferences: commit failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save preferences.",
        ) from exc

    _logger.info(
        "dashboard.preferences.saved user_id=%s widget_count=%d group_count=%d",
        user_id,
        len(body.widgets_json),
        len(body.groups_json or []),
    )

    return DashboardPreferencesResponse(
        id=pref.id,
        dashboard_key=pref.dashboard_key,
        layout_json=pref.layout_json or [],
        widgets_json=pref.widgets_json or [],
        groups_json=pref.groups_json,
        persona=pref.persona,
        is_default=pref.is_default,
        source="personal",
        updated_at=pref.updated_at,
    )


@router.post(
    "/dashboard/preferences/reset",
    response_model=DashboardPreferencesResponse,
    summary="Reset a view's preferences back to its template default.",
    tags=["Dashboard"],
)
def reset_dashboard_preferences(
    dashboard_key: str = Query("engineering_metrics"),
    template_key: str = Query("engineering"),
    persona: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user_id: Optional[int] = Depends(_get_user_id),
) -> DashboardPreferencesResponse:
    """Delete the user's custom preferences for a view and return the template default."""
    from services.metrics.dashboard_defaults import get_template

    if user_id is not None:
        db.query(DashboardPreference).filter(
            DashboardPreference.user_id == user_id,
            DashboardPreference.org_id == org_id,
            DashboardPreference.dashboard_key == dashboard_key,
        ).delete()
        try:
            db.commit()
        except Exception:
            db.rollback()

    # Resolve template: persona param takes precedence over template_key
    _PERSONA_MAP = {"em": "engineering", "vp": "management", "ciso": "security"}
    if persona:
        resolved_template = _PERSONA_MAP.get(persona.lower(), persona.lower())
    else:
        resolved_template = template_key

    # Determine template_key from the view if not supplied
    if dashboard_key.startswith("view_") and resolved_template == "engineering" and not persona:
        try:
            view_id = int(dashboard_key.split("_", 1)[1])
            view = db.query(DashboardView).filter(DashboardView.id == view_id, DashboardView.org_id == org_id).first()
            if view and view.template_key:
                resolved_template = view.template_key
        except (ValueError, AttributeError):
            pass

    defaults = get_template(resolved_template)
    return DashboardPreferencesResponse(
        dashboard_key=dashboard_key,
        layout_json=defaults.get("layout", []),
        widgets_json=defaults.get("widgets", []),
        groups_json=defaults.get("groups"),
        persona=persona,
        source="template",
        is_default=True,
    )


@router.get(
    "/dashboard/widget-catalog",
    response_model=WidgetCatalogResponse,
    summary="Return available widgets with metadata.",
    tags=["Dashboard"],
)
def get_widget_catalog(
    org_id: int = Depends(_require_org_id),
) -> WidgetCatalogResponse:
    """Return the full widget catalog with type, title, description, info, and sizes."""
    from api.v1.schemas.metrics import WidgetCatalogItem
    from services.metrics.dashboard_defaults import WIDGET_CATALOG

    items = [WidgetCatalogItem(**w) for w in WIDGET_CATALOG]
    return WidgetCatalogResponse(widgets=items, total=len(items))


# ── Metrics Page Access Settings ─────────────────────────────────

_DEFAULT_METRICS_ROLES = ["owner", "admin", "manager", "developer", "viewer"]


class MetricsAccessSettings(BaseModel):
    """Which org roles are allowed to access the Engineering Metrics page."""

    allowed_roles: List[str] = Field(default_factory=lambda: list(_DEFAULT_METRICS_ROLES))


def _get_governance_config(db: Session, org_id: int):
    """Return GovernanceConfig for org, creating a default row if absent."""
    from database.models.governance_models import GovernanceConfig

    cfg = db.query(GovernanceConfig).filter(GovernanceConfig.org_id == org_id).first()
    if not cfg:
        cfg = GovernanceConfig(org_id=org_id)
        db.add(cfg)
        try:
            db.commit()
            db.refresh(cfg)
        except Exception:
            db.rollback()
            cfg = db.query(GovernanceConfig).filter(GovernanceConfig.org_id == org_id).first()
    return cfg


@router.get(
    "/settings/access",
    response_model=MetricsAccessSettings,
    summary="Get which roles can access the Engineering Metrics page.",
    tags=["Dashboard"],
)
def get_metrics_access_settings(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
) -> MetricsAccessSettings:
    """Return which org roles are allowed to see the Engineering Metrics dashboard."""
    cfg = _get_governance_config(db, org_id)
    overrides = cfg.ide_overrides or {}
    allowed_roles = overrides.get("metrics_page_roles", _DEFAULT_METRICS_ROLES)
    return MetricsAccessSettings(allowed_roles=allowed_roles)


@router.put(
    "/settings/access",
    response_model=MetricsAccessSettings,
    summary="Update which roles can access the Engineering Metrics page (admin only).",
    tags=["Dashboard"],
)
def update_metrics_access_settings(
    body: MetricsAccessSettings,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
) -> MetricsAccessSettings:
    """Update allowed roles for the Engineering Metrics page. Requires admin or owner role."""
    user_role = user.get("org_role") or user.get("orgRole") or user.get("role") or ""
    if user_role not in ("owner", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only org owners and admins can update metrics access settings.",
        )

    cfg = _get_governance_config(db, org_id)
    overrides = dict(cfg.ide_overrides or {})
    overrides["metrics_page_roles"] = body.allowed_roles
    cfg.ide_overrides = overrides

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update access settings.",
        ) from exc

    return MetricsAccessSettings(allowed_roles=body.allowed_roles)
