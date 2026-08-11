"""Engineering metrics computation engine.

Each metric function:
- Takes: db session, org_id, period (start/end datetimes), optional filters
- Returns: dict with metric values
- Uses only SQL queries on existing tables (no LLM, no external calls)
- Target: <100ms per metric for 10K traces
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import case, distinct, func, literal, or_, tuple_
from sqlalchemy.orm import Session

from database.models.governance_models import AgentTrace
from database.models.metrics_models import (
    CodeAttribution,
    MetricsSnapshot,
    PRLineage,
)

_logger = logging.getLogger(__name__)

_EXPENSIVE_MODELS = frozenset(
    [
        "claude-opus-4",
        "claude-4-opus",
        "gpt-4",
        "gpt-4-turbo",
        "gpt-4o",
        "o1-preview",
        "o1-mini",
        "o3",
        "o3-mini",
        "o4-mini",
    ]
)


def _base_trace_filter(query, org_id: int, start: datetime, end: datetime):
    """Apply standard org + period filter to an AgentTrace query."""
    return query.filter(
        AgentTrace.org_id == org_id,
        AgentTrace.created_at.between(start, end),
    )


def _try_import_pr_model():
    """Lazily import PRAnalysisRun to avoid circular imports at module load."""
    from database.models.pr_analysis_models import PRAnalysisRun

    return PRAnalysisRun


def _pr_org_filter(PRAnalysisRun, db: Session, org_id: int):
    """Return a filter clause that scopes PRAnalysisRun rows to an org.

    PRAnalysisRun is project-scoped (project_id → projects.org_id), so we
    resolve through the Project model rather than using a direct org_id column.
    """
    try:
        from database.models.project_models import Project

        proj_ids = db.query(Project.id).filter(Project.org_id == org_id).scalar_subquery()
        return PRAnalysisRun.project_id.in_(proj_ids)
    except Exception:
        return False  # no-match sentinel; coerces to zero-row result


def _ai_assisted_pr_predicate(PRAnalysisRun, db: Session, org_id: int):
    """Return a SQLAlchemy condition matching AI-assisted PR analysis runs.

    A PR counts as AI-assisted when we have *any* evidence of agent
    involvement on its branch/PR.  We previously relied solely on
    ``agent_traces.branch_name == pr_analysis_runs.source_branch``, but MCP
    tool traces and several IDE flows never populate ``branch_name`` — which
    silently zeroed ``prs_ai_assisted`` even when AI clearly authored PRs
    (the trust-score endpoint reported them).  This reconciles the count by
    also honouring the IDE attribution link recorded in ``code_attributions``
    (repo + pr_number, or branch_name), which is the canonical IDE→PR signal.
    """
    # Branches that have *any* agent trace activity for this org.
    ai_branches = (
        db.query(AgentTrace.branch_name)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.branch_name.isnot(None),
        )
        .distinct()
        .subquery()
    )
    # Branches carrying AI-authored code attributions for this org.
    attr_branches = (
        db.query(CodeAttribution.branch_name)
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.contributor_type == "ai",
            CodeAttribution.branch_name.isnot(None),
        )
        .distinct()
        .subquery()
    )
    # (repo, pr_number) pairs carrying AI-authored code attributions.
    attr_pr_keys = (
        db.query(CodeAttribution.repo_name, CodeAttribution.pr_number)
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.contributor_type == "ai",
            CodeAttribution.repo_name.isnot(None),
            CodeAttribution.pr_number.isnot(None),
        )
        .distinct()
        .subquery()
    )

    return or_(
        PRAnalysisRun.source_branch.in_(db.query(ai_branches)),
        PRAnalysisRun.source_branch.in_(db.query(attr_branches)),
        tuple_(PRAnalysisRun.repo_full_name, PRAnalysisRun.pr_number).in_(
            db.query(attr_pr_keys)
        ),
    )


def compute_spend_time_series(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Spend aggregated by calendar day for trend charts.

    Returns daily cost buckets so the SpendTrendWidget can render a real
    time-series instead of synthetic random data.
    """
    from sqlalchemy import Date as SADate
    from sqlalchemy import cast

    rows = (
        db.query(
            cast(AgentTrace.created_at, SADate).label("day"),
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0).label("cost"),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
        )
        .group_by(cast(AgentTrace.created_at, SADate))
        .order_by(cast(AgentTrace.created_at, SADate))
        .all()
    )

    total = sum(float(r.cost) for r in rows)
    return {
        "buckets": [{"date": str(r.day), "cost_usd": round(float(r.cost), 6)} for r in rows],
        "total_cost_usd": round(total, 4),
    }


def compute_impact_insights(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Category 1: Link AI usage to throughput and quality."""
    PRAnalysisRun = _try_import_pr_model()

    ai_pr_predicate = _ai_assisted_pr_predicate(PRAnalysisRun, db, org_id)

    total_prs = (
        db.query(func.count(PRAnalysisRun.id))
        .filter(
            _pr_org_filter(PRAnalysisRun, db, org_id),
            PRAnalysisRun.created_at.between(period_start, period_end),
        )
        .scalar()
        or 0
    )

    ai_prs = (
        db.query(func.count(PRAnalysisRun.id))
        .filter(
            _pr_org_filter(PRAnalysisRun, db, org_id),
            PRAnalysisRun.created_at.between(period_start, period_end),
            ai_pr_predicate,
        )
        .scalar()
        or 0
    )

    manual_prs = total_prs - ai_prs

    total_traces = (
        db.query(func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
        )
        .scalar()
        or 0
    )

    ai_revert_count = (
        db.query(func.count(PRAnalysisRun.id))
        .filter(
            _pr_org_filter(PRAnalysisRun, db, org_id),
            PRAnalysisRun.created_at.between(period_start, period_end),
            PRAnalysisRun.was_reverted.is_(True),
            ai_pr_predicate,
        )
        .scalar()
        or 0
    )

    manual_revert_count = (
        db.query(func.count(PRAnalysisRun.id))
        .filter(
            _pr_org_filter(PRAnalysisRun, db, org_id),
            PRAnalysisRun.created_at.between(period_start, period_end),
            PRAnalysisRun.was_reverted.is_(True),
            ~ai_pr_predicate,
        )
        .scalar()
        or 0
    )

    # ── ROI estimation ──────────────────────────────────────────────────────
    # Pull developer hourly rate from org governance config if set
    hourly_rate_usd: Optional[float] = None
    try:
        from database.models.governance_models import GovernanceConfig

        cfg = db.query(GovernanceConfig).filter(GovernanceConfig.org_id == org_id).first()
        if cfg and cfg.developer_hourly_rate_usd:
            hourly_rate_usd = float(cfg.developer_hourly_rate_usd)
    except Exception:
        pass

    # Conservative estimate: each AI-assisted PR saves ~30% of avg review time
    # vs manual PR.  We approximate avg_review_hours = (total period / 8h work day)
    # but cap at a reasonable ceiling.  This is surfaced as an estimate, not a claim.
    # period_days = max(1, (period_end - period_start).days or 1)
    # ~15 min saved per AI PR on average (0.25h) — deliberately conservative
    estimated_hours_saved = round(ai_prs * 0.25, 1)
    estimated_cost_saved_usd = round(estimated_hours_saved * hourly_rate_usd, 2) if hourly_rate_usd else 0.0

    return {
        "prs_ai_assisted": ai_prs,
        "prs_manual": manual_prs,
        "total_traces": total_traces,
        "agent_contribution_pct": round((ai_prs / total_prs * 100) if total_prs else 0, 1),
        "quality_delta": {
            "revert_rate_ai": round((ai_revert_count / ai_prs) if ai_prs else 0, 3),
            "revert_rate_manual": round((manual_revert_count / manual_prs) if manual_prs else 0, 3),
        },
        "estimated_hours_saved": estimated_hours_saved,
        "estimated_cost_saved_usd": estimated_cost_saved_usd,
        "developer_hourly_rate_usd": hourly_rate_usd,
    }


def compute_workflow_insights(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Category 2: How AI shapes work -- intent distribution."""
    intent_rows = (
        db.query(AgentTrace.prompt_intent, func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.prompt_intent.isnot(None),
        )
        .group_by(AgentTrace.prompt_intent)
        .all()
    )

    mode_rows = (
        db.query(AgentTrace.composer_mode, func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.composer_mode.isnot(None),
        )
        .group_by(AgentTrace.composer_mode)
        .all()
    )

    bg_count = (
        db.query(func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.is_background_agent.is_(True),
        )
        .scalar()
        or 0
    )

    return {
        "intent_distribution": {row[0]: row[1] for row in intent_rows},
        "mode_distribution": {row[0]: row[1] for row in mode_rows},
        "background_agent_traces": bg_count,
    }


def compute_spend_insights(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
    group_by: str = "model",
) -> Dict[str, Any]:
    """Category 3: Spend by model, team, initiative."""
    group_col = {
        "model": AgentTrace.model_id,
        "feature": AgentTrace.feature_tag,
        "user": AgentTrace.user_id,
    }.get(group_by, AgentTrace.model_id)

    rows = (
        db.query(
            group_col,
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0),
            func.sum(AgentTrace.input_tokens),
            func.sum(AgentTrace.output_tokens),
            func.count(AgentTrace.id),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
        )
        .group_by(group_col)
        .all()
    )

    total_cost = sum(float(r[1]) for r in rows)
    breakdown = []
    for row in rows:
        breakdown.append(
            {
                "key": str(row[0]) if row[0] else "unknown",
                "cost_usd": round(float(row[1]), 4),
                "input_tokens": row[2] or 0,
                "output_tokens": row[3] or 0,
                "trace_count": row[4],
                "pct_of_total": round((float(row[1]) / total_cost * 100) if total_cost else 0, 1),
            }
        )

    return {
        "group_by": group_by,
        "total_cost_usd": round(total_cost, 4),
        "breakdown": sorted(breakdown, key=lambda x: x["cost_usd"], reverse=True),
    }


def compute_task_usage(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Category 5: Usage by event type."""
    event_rows = (
        db.query(AgentTrace.event_type, func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
        )
        .group_by(AgentTrace.event_type)
        .all()
    )

    return {
        "event_type_distribution": {row[0]: row[1] for row in event_rows},
        "total_events": sum(row[1] for row in event_rows),
    }


def compute_acceptance_rate(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Category 6: AI code acceptance rates."""
    outcome_rows = (
        db.query(AgentTrace.generation_outcome, func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.generation_outcome.isnot(None),
        )
        .group_by(AgentTrace.generation_outcome)
        .all()
    )

    outcome_map = {row[0]: row[1] for row in outcome_rows}
    total = sum(outcome_map.values()) or 1
    accepted = outcome_map.get("accepted", 0) + outcome_map.get("completed", 0)

    total_attributions = (
        db.query(func.count(CodeAttribution.id))
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.created_at.between(period_start, period_end),
            CodeAttribution.contributor_type == "ai",
        )
        .scalar()
        or 0
    )

    survived = (
        db.query(func.count(CodeAttribution.id))
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.created_at.between(period_start, period_end),
            CodeAttribution.contributor_type == "ai",
            CodeAttribution.survival_30d.is_(True),
        )
        .scalar()
        or 0
    )

    return {
        "ide_acceptance_rate": round(accepted / total, 3),
        "outcome_distribution": outcome_map,
        "code_attributions_total": total_attributions,
        "code_survival_30d_rate": round((survived / total_attributions) if total_attributions else 0, 3),
    }


def compute_review_time(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Category 7: Review time -- AI-assisted vs manual PRs."""
    PRAnalysisRun = _try_import_pr_model()

    ai_branches = (
        db.query(AgentTrace.branch_name)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.branch_name.isnot(None),
        )
        .distinct()
        .subquery()
    )

    is_ai = PRAnalysisRun.source_branch.in_(db.query(ai_branches))

    duration_expr = (
        func.extract(
            "epoch",
            PRAnalysisRun.updated_at - PRAnalysisRun.created_at,
        )
        / 3600
    )

    rows = (
        db.query(
            case(
                (is_ai, literal("ai")),
                else_=literal("manual"),
            ).label("origin"),
            func.count(PRAnalysisRun.id),
            func.avg(duration_expr),
        )
        .filter(
            _pr_org_filter(PRAnalysisRun, db, org_id),
            PRAnalysisRun.created_at.between(period_start, period_end),
        )
        .group_by("origin")
        .all()
    )

    result = {}
    for row in rows:
        result[row[0]] = {
            "pr_count": row[1],
            "avg_review_hours": round(float(row[2] or 0), 1),
        }

    return result


def compute_defect_rate(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Category 8: Defects by origin (AI vs human)."""
    PRAnalysisRun = _try_import_pr_model()

    ai_branches = (
        db.query(AgentTrace.branch_name)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.branch_name.isnot(None),
        )
        .distinct()
        .subquery()
    )

    is_ai = PRAnalysisRun.source_branch.in_(db.query(ai_branches))

    rows = (
        db.query(
            case(
                (is_ai, literal("ai")),
                else_=literal("manual"),
            ).label("origin"),
            func.count(PRAnalysisRun.id),
            func.sum(
                case(
                    (PRAnalysisRun.was_reverted.is_(True), 1),
                    else_=0,
                )
            ),
        )
        .filter(
            _pr_org_filter(PRAnalysisRun, db, org_id),
            PRAnalysisRun.created_at.between(period_start, period_end),
        )
        .group_by("origin")
        .all()
    )

    result = {}
    for row in rows:
        total = row[1] or 1
        reverted = row[2] or 0
        result[row[0]] = {
            "total_prs": total,
            "reverted_prs": reverted,
            "defect_rate": round(reverted / total, 3),
        }

    return result


def compute_code_turnover(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Category 9: AI code survival at 30/60/90 day windows."""
    for window, col in [
        ("30d", CodeAttribution.survival_30d),
        ("60d", CodeAttribution.survival_60d),
        ("90d", CodeAttribution.survival_90d),
    ]:
        pass

    survival = {}
    for window_name, col in [
        ("30d", CodeAttribution.survival_30d),
        ("60d", CodeAttribution.survival_60d),
        ("90d", CodeAttribution.survival_90d),
    ]:
        total = (
            db.query(func.count(CodeAttribution.id))
            .filter(
                CodeAttribution.org_id == org_id,
                CodeAttribution.created_at.between(period_start, period_end),
                CodeAttribution.contributor_type == "ai",
                col.isnot(None),
            )
            .scalar()
            or 0
        )
        survived = (
            db.query(func.count(CodeAttribution.id))
            .filter(
                CodeAttribution.org_id == org_id,
                CodeAttribution.created_at.between(period_start, period_end),
                CodeAttribution.contributor_type == "ai",
                col.is_(True),
            )
            .scalar()
            or 0
        )
        survival[window_name] = {
            "total": total,
            "survived": survived,
            "rate": round((survived / total) if total else 0, 3),
        }

    return {"ai_code_survival": survival}


def compute_feature_velocity(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Category 10: Feature delivery speed with AI."""
    rows = (
        db.query(
            AgentTrace.feature_tag,
            func.count(distinct(AgentTrace.id)),
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0),
            func.min(AgentTrace.created_at),
            func.max(AgentTrace.created_at),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.feature_tag.isnot(None),
        )
        .group_by(AgentTrace.feature_tag)
        .all()
    )

    features = []
    for row in rows:
        duration_hours = None
        if row[3] and row[4]:
            duration_hours = round((row[4] - row[3]).total_seconds() / 3600, 1)
        features.append(
            {
                "feature_tag": row[0],
                "trace_count": row[1],
                "total_cost_usd": round(float(row[2]), 4),
                "duration_hours": duration_hours,
            }
        )

    return {
        "features": sorted(
            features,
            key=lambda f: f["trace_count"],
            reverse=True,
        ),
        "total_features": len(features),
    }


def compute_lead_time(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Category 11: DORA lead-time metric (merge to production)."""
    PRAnalysisRun = _try_import_pr_model()

    lead_time_expr = (
        func.extract(
            "epoch",
            PRAnalysisRun.deployed_at - PRAnalysisRun.updated_at,
        )
        / 3600
    )
    deployed = (
        db.query(
            func.avg(lead_time_expr),
            func.count(PRAnalysisRun.id),
        )
        .filter(
            _pr_org_filter(PRAnalysisRun, db, org_id),
            PRAnalysisRun.created_at.between(period_start, period_end),
            PRAnalysisRun.deployed_at.isnot(None),
        )
        .first()
    )

    return {
        "avg_lead_time_hours": round(float(deployed[0] or 0), 1),
        "deployed_pr_count": deployed[1] or 0,
    }


def compute_cost_per_feature(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Category 12: Per-feature unit economics."""
    rows = (
        db.query(
            AgentTrace.feature_tag,
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0),
            func.count(AgentTrace.id),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.feature_tag.isnot(None),
        )
        .group_by(AgentTrace.feature_tag)
        .all()
    )

    features = []
    for row in rows:
        fix_cost = (
            db.query(func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0))
            .join(
                PRLineage,
                PRLineage.parent_feature_tag == row[0],
            )
            .filter(PRLineage.lineage_type == "fix")
            .scalar()
            or 0
        )
        features.append(
            {
                "feature_tag": row[0],
                "dev_cost_usd": round(float(row[1]), 4),
                "fix_cost_usd": round(float(fix_cost), 4),
                "total_cost_usd": round(float(row[1]) + float(fix_cost), 4),
                "trace_count": row[2],
            }
        )

    return {
        "features": sorted(
            features,
            key=lambda f: f["total_cost_usd"],
            reverse=True,
        ),
    }


def compute_pre_pr_metrics(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
    branch: Optional[str] = None,
    feature_tag: Optional[str] = None,
) -> Dict[str, Any]:
    """Category 13: AI usage during development."""
    q = db.query(
        func.count(AgentTrace.id),
        func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0),
        func.sum(AgentTrace.input_tokens),
        func.sum(AgentTrace.output_tokens),
        func.count(distinct(AgentTrace.conversation_id)),
    ).filter(
        AgentTrace.org_id == org_id,
        AgentTrace.created_at.between(period_start, period_end),
        AgentTrace.pr_phase == "pre_pr",
    )

    if branch:
        q = q.filter(AgentTrace.branch_name == branch)
    if feature_tag:
        q = q.filter(AgentTrace.feature_tag == feature_tag)

    row = q.first()

    retry_count = (
        db.query(func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.pr_phase == "pre_pr",
            AgentTrace.retry_of_trace_id.isnot(None),
        )
        .scalar()
        or 0
    )

    intent_rows = (
        db.query(AgentTrace.prompt_intent, func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.pr_phase == "pre_pr",
            AgentTrace.prompt_intent.isnot(None),
        )
        .group_by(AgentTrace.prompt_intent)
        .all()
    )

    trace_count = row[0] or 0
    return {
        "trace_count": trace_count,
        "total_spend_usd": round(float(row[1] or 0), 4),
        "total_input_tokens": row[2] or 0,
        "total_output_tokens": row[3] or 0,
        "session_count": row[4] or 0,
        "retry_rate": round((retry_count / trace_count) if trace_count else 0, 3),
        "intent_distribution": {r[0]: r[1] for r in intent_rows},
    }


def compute_post_pr_metrics(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
    branch: Optional[str] = None,
    pr_number: Optional[int] = None,
) -> Dict[str, Any]:
    """Category 14: AI usage during review and shipping."""
    q = db.query(
        func.count(AgentTrace.id),
        func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0),
        func.sum(AgentTrace.input_tokens),
        func.sum(AgentTrace.output_tokens),
    ).filter(
        AgentTrace.org_id == org_id,
        AgentTrace.created_at.between(period_start, period_end),
        AgentTrace.pr_phase == "post_pr",
    )

    if branch:
        q = q.filter(AgentTrace.branch_name == branch)

    row = q.first()

    intent_rows = (
        db.query(
            AgentTrace.prompt_intent,
            func.count(AgentTrace.id),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.pr_phase == "post_pr",
            AgentTrace.prompt_intent.isnot(None),
        )
        .group_by(AgentTrace.prompt_intent)
        .all()
    )

    # ── Lineage-based fix / enhancement PR counts ─────────────────────────────
    fix_pr_count = 0
    enhancement_pr_count = 0
    total_fix_cost_usd = 0.0
    time_to_first_fix_hours: Optional[float] = None

    try:
        from database.models.pr_analysis_models import PRAnalysisRun

        # Count lineage rows for PRs that were merged in the period
        fix_rows = (
            db.query(
                PRLineage.lineage_type,
                func.count(PRLineage.id),
                func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0),
            )
            .join(
                PRAnalysisRun,
                PRAnalysisRun.pr_number == PRLineage.child_pr_id,
            )
            .outerjoin(
                AgentTrace,
                (AgentTrace.org_id == org_id) & AgentTrace.branch_name.isnot(None),
            )
            .filter(
                _pr_org_filter(PRAnalysisRun, db, org_id),
                PRAnalysisRun.created_at.between(period_start, period_end),
                PRLineage.lineage_type.in_(["fix", "enhancement"]),
            )
            .group_by(PRLineage.lineage_type)
            .all()
        )

        for ltype, count, cost in fix_rows:
            if ltype == "fix":
                fix_pr_count = count
                total_fix_cost_usd = round(float(cost), 4)
            elif ltype == "enhancement":
                enhancement_pr_count = count

        # Earliest fix PR merged_at relative to its parent's merged_at
        if fix_pr_count > 0:
            ttff_row = (
                db.query(
                    func.min(PRAnalysisRun.created_at),
                )
                .join(PRLineage, PRLineage.child_pr_id == PRAnalysisRun.pr_number)
                .filter(
                    _pr_org_filter(PRAnalysisRun, db, org_id),
                    PRAnalysisRun.created_at.between(period_start, period_end),
                    PRLineage.lineage_type == "fix",
                )
                .scalar()
            )
            if ttff_row:
                delta = (ttff_row - period_start).total_seconds() / 3600
                time_to_first_fix_hours = round(max(0.0, delta), 1)
    except Exception:
        pass

    return {
        "trace_count": row[0] or 0,
        "total_spend_usd": round(float(row[1] or 0), 4),
        "total_input_tokens": row[2] or 0,
        "total_output_tokens": row[3] or 0,
        "intent_distribution": {r[0]: r[1] for r in intent_rows},
        "fix_pr_count": fix_pr_count,
        "enhancement_pr_count": enhancement_pr_count,
        "total_fix_cost_usd": total_fix_cost_usd,
        "time_to_first_fix_hours": time_to_first_fix_hours,
    }


def materialize_all(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> int:
    """Compute all 14 categories, write to metrics_snapshots, and warm Redis cache.

    Returns number of snapshot rows written.

    After the DB flush the results are also written to the Redis metrics cache
    so subsequent API reads can be served without a Postgres round-trip.
    The cache write is non-fatal: a Redis outage will not prevent the DB write.
    """
    args = (db, org_id, period_start, period_end)
    categories: List[tuple[str, Dict[str, Any]]] = [
        ("impact_insights", compute_impact_insights(*args)),
        ("workflow_insights", compute_workflow_insights(*args)),
        ("spend_insights", compute_spend_insights(*args)),
        ("task_usage", compute_task_usage(*args)),
        ("acceptance_rate", compute_acceptance_rate(*args)),
        ("review_time", compute_review_time(*args)),
        ("defect_rate", compute_defect_rate(*args)),
        ("code_turnover", compute_code_turnover(*args)),
        ("feature_velocity", compute_feature_velocity(*args)),
        ("lead_time", compute_lead_time(*args)),
        ("cost_per_feature", compute_cost_per_feature(*args)),
        ("pre_pr_metrics", compute_pre_pr_metrics(*args)),
        ("post_pr_metrics", compute_post_pr_metrics(*args)),
    ]

    db.query(MetricsSnapshot).filter(
        MetricsSnapshot.org_id == org_id,
        MetricsSnapshot.period_start == period_start,
        MetricsSnapshot.period_end == period_end,
    ).delete(synchronize_session=False)

    written = 0
    for category_name, data in categories:
        snapshot = MetricsSnapshot(
            org_id=org_id,
            metric_category=category_name,
            metric_name=category_name,
            period_start=period_start,
            period_end=period_end,
            value_json=data,
        )
        db.add(snapshot)
        written += 1

    db.flush()
    _logger.info(
        "materialize_all: org=%s period=%s..%s snapshots=%s",
        org_id,
        period_start.isoformat(),
        period_end.isoformat(),
        written,
    )

    # Write-through to Redis cache so API can serve instantly next request
    try:
        from services.cache.metrics_cache import write_all_categories

        write_all_categories(
            org_id,
            period_start,
            period_end,
            {name: data for name, data in categories},
        )
    except Exception as cache_exc:
        _logger.warning("materialize_all: Redis cache write failed (non-fatal): %s", cache_exc)

    return written


def compute_all_metrics(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Compute all metric categories and return as a dict keyed by category name.

    Used by the report builder (Phase 3) to generate digests and executive reports.
    Does not write to the database — call ``materialize_all`` for persistence.
    """
    args = (db, org_id, period_start, period_end)
    return {
        "impact": compute_impact_insights(*args),
        "workflow": compute_workflow_insights(*args),
        "spend": compute_spend_insights(*args),
        "task_usage": compute_task_usage(*args),
        "acceptance": compute_acceptance_rate(*args),
        "review_time": compute_review_time(*args),
        "defect_rate": compute_defect_rate(*args),
        "code_turnover": compute_code_turnover(*args),
        "feature_velocity": compute_feature_velocity(*args),
        "lead_time": compute_lead_time(*args),
        "cost_per_feature": compute_cost_per_feature(*args),
        "pre_pr": compute_pre_pr_metrics(*args),
        "post_pr": compute_post_pr_metrics(*args),
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
    }
