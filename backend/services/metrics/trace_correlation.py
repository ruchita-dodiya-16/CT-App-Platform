"""Trace Correlation Engine (Phase 3).

Builds the full prompt-to-production chain by joining:
  agent_traces.branch_name
    → pr_analysis_runs.source_branch
    → code_attributions
    → deployment events (inferred from PR merge state)

Correlation summaries are stored as MetricsSnapshot rows with
metric_category="correlation".
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List


def _serialize_chain(chain: Dict[str, Any]) -> Dict[str, Any]:
    """Convert datetime values in a chain dict to ISO strings for JSON storage."""
    result = {}
    for k, v in chain.items():
        if isinstance(v, datetime):
            result[k] = v.isoformat()
        else:
            result[k] = v
    return result


from sqlalchemy import func
from sqlalchemy.orm import Session

from database.models.governance_models import AgentTrace
from database.models.metrics_models import (
    CodeAttribution,
    MetricsSnapshot,
)

_logger = logging.getLogger(__name__)


def _try_import_pr_model():
    from database.models.pr_analysis_models import PRAnalysisRun

    return PRAnalysisRun


def build_correlation_chain(
    db: Session,
    org_id: int,
    branch_name: str,
) -> Dict[str, Any]:
    """Build the full prompt → code → PR → deploy chain for a branch.

    Returns a dict with keys:
        conversation_id, branch_name, commit_sha, pr_number,
        first_trace_at, last_trace_at, trace_count,
        has_pr, has_attribution, has_deployment,
        pr_state, pr_merged_at
    """
    PRAnalysisRun = _try_import_pr_model()

    # --- Trace span for this branch ---
    trace_row = (
        db.query(
            func.min(AgentTrace.created_at).label("first_at"),
            func.max(AgentTrace.created_at).label("last_at"),
            func.count(AgentTrace.id).label("cnt"),
            func.max(AgentTrace.conversation_id).label("conversation_id"),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.branch_name == branch_name,
        )
        .one_or_none()
    )

    chain: Dict[str, Any] = {
        "branch_name": branch_name,
        "trace_count": 0,
        "first_trace_at": None,
        "last_trace_at": None,
        "conversation_id": None,
        "has_pr": False,
        "has_attribution": False,
        "has_deployment": False,
        "pr_number": None,
        "pr_state": None,
        "pr_merged_at": None,
        "commit_sha": None,
    }

    if trace_row and trace_row.cnt:
        chain.update(
            {
                "trace_count": trace_row.cnt,
                "first_trace_at": trace_row.first_at,
                "last_trace_at": trace_row.last_at,
                "conversation_id": trace_row.conversation_id,
            }
        )

    # --- PR for this branch ---
    try:
        from database.models.project_models import Project

        proj_ids = db.query(Project.id).filter(Project.org_id == org_id).scalar_subquery()
        pr = (
            db.query(PRAnalysisRun)
            .filter(
                PRAnalysisRun.project_id.in_(proj_ids),
                PRAnalysisRun.source_branch == branch_name,
            )
            .order_by(PRAnalysisRun.created_at.desc())
            .first()
        )
        if pr:
            chain["has_pr"] = True
            chain["pr_number"] = getattr(pr, "pr_number", None)
            chain["pr_state"] = getattr(pr, "status", None)
            chain["pr_merged_at"] = getattr(pr, "merged_at", None)
            chain["has_deployment"] = chain["pr_merged_at"] is not None
    except Exception as exc:
        _logger.debug("trace_correlation.build_chain: pr lookup failed branch=%s: %s", branch_name, exc)

    # --- Code attribution for this branch ---
    attr_count = (
        db.query(func.count(CodeAttribution.id))
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.branch_name == branch_name,
        )
        .scalar()
        or 0
    )
    chain["has_attribution"] = attr_count > 0

    _logger.info(
        "correlation.chain.built branch=%s trace_count=%d has_pr=%s has_deploy=%s",
        branch_name,
        chain["trace_count"],
        chain["has_pr"],
        chain["has_deployment"],
    )
    return chain


def correlate_period(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> int:
    """Batch-correlate all branches with traces in the given period.

    For each branch that has traces in the window, builds a correlation chain
    and stores/updates a MetricsSnapshot with metric_category="correlation".

    Returns the number of correlation records created or updated.
    """
    # Collect distinct branches that have activity in window
    branches: List[str] = [
        row[0]
        for row in db.query(AgentTrace.branch_name)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.branch_name.isnot(None),
            AgentTrace.created_at.between(period_start, period_end),
        )
        .distinct()
        .all()
        if row[0]
    ]

    count = 0
    for branch in branches:
        try:
            chain = build_correlation_chain(db, org_id, branch)

            # Upsert snapshot
            existing = (
                db.query(MetricsSnapshot)
                .filter(
                    MetricsSnapshot.org_id == org_id,
                    MetricsSnapshot.metric_category == "correlation",
                    MetricsSnapshot.metric_name == "chain",
                    MetricsSnapshot.dimension_key == "branch",
                    MetricsSnapshot.dimension_value == branch,
                )
                .first()
            )

            snap_data = {
                "org_id": org_id,
                "metric_category": "correlation",
                "metric_name": "chain",
                "dimension_key": "branch",
                "dimension_value": branch,
                "value_json": _serialize_chain(chain),
                "period_start": period_start,
                "period_end": period_end,
                "computed_at": datetime.now(timezone.utc),
            }

            if existing:
                for k, v in snap_data.items():
                    setattr(existing, k, v)
            else:
                db.add(MetricsSnapshot(**snap_data))
            count += 1
        except Exception as exc:
            db.rollback()
            _logger.warning(
                "correlate_period: org=%d branch=%s failed: %s",
                org_id,
                branch,
                exc,
            )

    if count:
        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            _logger.error("correlate_period: commit failed org=%d: %s", org_id, exc)

    _logger.info(
        "correlate_period: org=%d branches=%d correlated=%d",
        org_id,
        len(branches),
        count,
    )
    return count
