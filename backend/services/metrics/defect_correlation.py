"""Defect Correlation Engine (Phase 3).

Links security alerts, reverted PRs, and bug issues back to their
AI-generated or human-written origin using the code_attributions table.
Feeds into Category 8 (Defect Rate Analysis) of the metrics engine.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy import func
from sqlalchemy.orm import Session

from database.models.metrics_models import CodeAttribution

_logger = logging.getLogger(__name__)


def _try_import_pr_model():
    from database.models.pr_analysis_models import PRAnalysisRun

    return PRAnalysisRun


def _attribution_for_file(
    db: Session,
    org_id: int,
    file_path: str,
) -> Dict[str, Any]:
    """Look up the most recent attribution record for a file path."""
    row = (
        db.query(
            CodeAttribution.contributor_type,
            CodeAttribution.model_id,
            CodeAttribution.branch_name,
            CodeAttribution.commit_sha,
            CodeAttribution.created_at,
        )
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.file_path == file_path,
        )
        .order_by(CodeAttribution.created_at.desc())
        .first()
    )
    if not row:
        return {"found": False, "origin": "unknown", "confidence": 0.0}

    return {
        "found": True,
        "origin": row.contributor_type or "unknown",
        "model_id": row.model_id,
        "branch_name": row.branch_name,
        "commit_sha": row.commit_sha,
        "attribution_at": row.created_at.isoformat() if row.created_at else None,
        "confidence": 0.85 if row.contributor_type in {"ai", "human"} else 0.5,
    }


def correlate_security_alert(
    db: Session,
    org_id: int,
    alert_file_path: str,
    alert_type: str,
    severity: str,
) -> Dict[str, Any]:
    """Determine AI vs human origin for a security alert file.

    Queries code_attributions for the file path to identify who authored
    the code that triggered the alert.

    Returns dict with: origin, confidence, model_id, alert_type, severity,
    file_path, attribution details.
    """
    attr = _attribution_for_file(db, org_id, alert_file_path)

    result = {
        "alert_type": alert_type,
        "severity": severity,
        "file_path": alert_file_path,
        **attr,
    }

    _logger.info(
        "defect.correlation.result alert_type=%s file_path=%s origin=%s confidence=%.2f",
        alert_type,
        alert_file_path,
        result.get("origin"),
        result.get("confidence", 0.0),
    )
    return result


def correlate_revert(
    db: Session,
    org_id: int,
    reverted_pr_id: int,
) -> Dict[str, Any]:
    """Find attribution for a reverted PR and classify its origin.

    Looks up code_attributions linked to the PR's branch, then aggregates
    AI vs human line counts to determine dominant origin.

    Returns dict with: origin, ai_lines, human_lines, confidence, pr_id.
    """
    PRAnalysisRun = _try_import_pr_model()

    try:
        pr = db.query(PRAnalysisRun).filter(PRAnalysisRun.id == reverted_pr_id).first()
    except Exception:
        pr = None

    branch = getattr(pr, "source_branch", None) if pr else None

    if not branch:
        return {
            "pr_id": reverted_pr_id,
            "origin": "unknown",
            "confidence": 0.0,
            "ai_lines": 0,
            "human_lines": 0,
        }

    rows = (
        db.query(
            CodeAttribution.contributor_type,
            func.coalesce(func.sum(CodeAttribution.ai_line_count), 0).label("ai_lines"),
            func.coalesce(func.sum(CodeAttribution.total_line_count), 0).label("total_lines"),
        )
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.branch_name == branch,
        )
        .group_by(CodeAttribution.contributor_type)
        .all()
    )

    ai_lines = sum(r.ai_lines for r in rows if r.contributor_type == "ai")
    total_lines = sum(r.total_lines for r in rows) or 1
    ai_ratio = ai_lines / total_lines
    origin = "ai" if ai_ratio >= 0.5 else "human"

    result = {
        "pr_id": reverted_pr_id,
        "branch": branch,
        "origin": origin,
        "ai_ratio": round(ai_ratio, 3),
        "ai_lines": ai_lines,
        "human_lines": total_lines - ai_lines,
        "confidence": round(min(abs(ai_ratio - 0.5) * 2 + 0.5, 1.0), 2),
    }

    _logger.info(
        "defect.correlation.result alert_type=revert file_path=%s origin=%s confidence=%.2f",
        branch,
        origin,
        result["confidence"],
    )
    return result


def correlate_bug_issue(
    db: Session,
    org_id: int,
    issue_pr_refs: List[int],
) -> Dict[str, Any]:
    """Correlate a bug issue (linked to PR IDs) back to AI/human origin.

    Aggregates attribution across all referenced PRs.

    Returns dict with: origin, ai_prs, human_prs, total_prs, confidence.
    """
    if not issue_pr_refs:
        return {"origin": "unknown", "confidence": 0.0, "ai_prs": 0, "human_prs": 0, "total_prs": 0}

    ai_prs = 0
    human_prs = 0

    for pr_id in issue_pr_refs:
        result = correlate_revert(db, org_id, pr_id)
        if result.get("origin") == "ai":
            ai_prs += 1
        elif result.get("origin") == "human":
            human_prs += 1

    total = ai_prs + human_prs or 1
    ai_ratio = ai_prs / total
    origin = "ai" if ai_ratio >= 0.5 else "human"

    return {
        "origin": origin,
        "ai_prs": ai_prs,
        "human_prs": human_prs,
        "total_prs": len(issue_pr_refs),
        "confidence": round(min(abs(ai_ratio - 0.5) * 2 + 0.5, 1.0), 2),
    }


def compute_defect_rates(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Compute defect rates per 1000 LOC: AI-generated vs human-written.

    Uses code_attributions survival flags as a proxy for defects (lines
    that did not survive 30 days indicate potential churn/defects).

    Returns dict with: ai_defect_rate, human_defect_rate, ai_total_lines,
    human_total_lines, ai_churned_lines, human_churned_lines.
    """
    rows = (
        db.query(
            CodeAttribution.contributor_type,
            func.coalesce(func.sum(CodeAttribution.ai_line_count), 0).label("ai_lines"),
            func.coalesce(func.sum(CodeAttribution.total_line_count), 0).label("total_lines"),
            func.count(CodeAttribution.id).label("record_count"),
        )
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.created_at.between(period_start, period_end),
        )
        .group_by(CodeAttribution.contributor_type)
        .all()
    )

    # Also count attributions where survival_30d is False (churned/defective)
    churned_rows = (
        db.query(
            CodeAttribution.contributor_type,
            func.count(CodeAttribution.id).label("churned"),
        )
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.created_at.between(period_start, period_end),
            CodeAttribution.survival_30d.is_(False),
        )
        .group_by(CodeAttribution.contributor_type)
        .all()
    )
    churned_map = {r.contributor_type: r.churned for r in churned_rows}

    ai_total = 0
    human_total = 0

    for r in rows:
        if r.contributor_type == "ai":
            ai_total = r.ai_lines
        else:
            human_total = r.total_lines - r.ai_lines if r.total_lines > r.ai_lines else r.total_lines

    ai_churned = churned_map.get("ai", 0)
    human_churned = churned_map.get("human", 0)

    ai_defect_rate = (ai_churned / max(ai_total, 1)) * 1000
    human_defect_rate = (human_churned / max(human_total, 1)) * 1000

    return {
        "ai_defect_rate": round(ai_defect_rate, 2),
        "human_defect_rate": round(human_defect_rate, 2),
        "ai_total_lines": ai_total,
        "human_total_lines": human_total,
        "ai_churned_lines": ai_churned,
        "human_churned_lines": human_churned,
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
    }
