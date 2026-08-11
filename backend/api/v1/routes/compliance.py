"""Compliance API routes — customer-facing evidence, export, coverage, and NL ask.

Delegates to Brain API via brain_bridge. All calls are flag-gated and
best-effort: if Brain is unavailable, the endpoint returns 503.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.v1.schemas.compliance import (
    ComplianceAskRequest,
    ComplianceAskResponse,
    ComplianceCoverageResponse,
    ComplianceEvidenceRequest,
    ComplianceEvidenceResponse,
    ComplianceExportRequest,
    ComplianceExportResponse,
)
from services.rbac import get_current_user, require_org_permission

try:
    from services.brain_bridge import (
        compliance_ask,
        compliance_coverage,
        compliance_evidence,
        compliance_export,
    )
    from services.brain_bridge import (
        flags as _brain_flags,
    )
except Exception:  # pragma: no cover
    _brain_flags = None  # type: ignore[assignment]
    compliance_evidence = None  # type: ignore[assignment]
    compliance_export = None  # type: ignore[assignment]
    compliance_coverage = None  # type: ignore[assignment]
    compliance_ask = None  # type: ignore[assignment]

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/compliance")

_comp_read = Depends(require_org_permission("governance", "read"))
_comp_write = Depends(require_org_permission("governance", "analyze"))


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


# ── Evidence ────────────────────────────────────────────────────────


@router.post(
    "/evidence",
    response_model=ComplianceEvidenceResponse,
)
async def collect_evidence(
    body: ComplianceEvidenceRequest,
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_comp_read,
):
    """Collect compliance evidence for a framework and period."""
    if _brain_flags is None or not _brain_flags.compliance:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Compliance service is not enabled",
        )
    result = await compliance_evidence(
        org_id=org_id,
        framework=body.framework.value,
        scope=body.scope,
        period=body.period,
        jwt=user.get("raw_token"),
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Compliance evidence service unavailable",
        )
    return ComplianceEvidenceResponse(
        framework=body.framework.value,
        scope=body.scope,
        period=body.period,
        **{k: v for k, v in result.items() if k not in ("framework", "scope", "period")},
    )


# ── Export ──────────────────────────────────────────────────────────


@router.post(
    "/export",
    response_model=ComplianceExportResponse,
)
async def export_evidence(
    body: ComplianceExportRequest,
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_comp_read,
):
    """Generate a signed compliance evidence package."""
    if _brain_flags is None or not _brain_flags.compliance:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Compliance service is not enabled",
        )
    result = await compliance_export(
        org_id=org_id,
        framework=body.framework.value,
        scope=body.scope,
        period=body.period,
        format=body.format.value,
        narratives=body.narratives,
        remediation=body.remediation,
        jwt=user.get("raw_token"),
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Compliance export service unavailable",
        )
    return ComplianceExportResponse(
        framework=body.framework.value,
        scope=body.scope,
        period=body.period,
        format=body.format.value,
        **{k: v for k, v in result.items() if k not in ("framework", "scope", "period", "format")},
    )


# ── Coverage ────────────────────────────────────────────────────────


@router.get(
    "/coverage",
    response_model=ComplianceCoverageResponse,
)
async def get_coverage(
    framework: str = Query(..., description="Compliance framework, e.g. soc2"),
    since: str = Query("90d"),
    remediation: bool = Query(False),
    executive: bool = Query(False),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_comp_read,
):
    """Per-control coverage dashboard with optional gap analysis."""
    if _brain_flags is None or not _brain_flags.compliance:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Compliance service is not enabled",
        )
    result = await compliance_coverage(
        org_id=org_id,
        framework=framework,
        since=since,
        remediation=remediation,
        executive=executive,
        jwt=user.get("raw_token"),
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Compliance coverage service unavailable",
        )
    return ComplianceCoverageResponse(
        framework=framework,
        since=since,
        **{k: v for k, v in result.items() if k not in ("framework", "since")},
    )


# ── Ask (NL query) ─────────────────────────────────────────────────


@router.post(
    "/ask",
    response_model=ComplianceAskResponse,
)
async def ask_compliance(
    body: ComplianceAskRequest,
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_comp_write,
):
    """Natural language compliance query."""
    if _brain_flags is None or not _brain_flags.nl_query:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Compliance NL query service is not enabled",
        )
    result = await compliance_ask(
        org_id=org_id,
        question=body.question,
        framework=body.framework.value if body.framework else None,
        jwt=user.get("raw_token"),
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Compliance ask service unavailable",
        )
    return ComplianceAskResponse(
        question=body.question,
        framework=body.framework.value if body.framework else None,
        **{k: v for k, v in result.items() if k not in ("question", "framework")},
    )
