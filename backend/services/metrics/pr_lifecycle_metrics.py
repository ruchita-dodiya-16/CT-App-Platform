"""Pre-PR / Post-PR split logic and comparison.

The correlation key is branch_name. A PR's "opened at" timestamp divides
all agent_traces on that branch into two buckets:
- Pre-PR: traces created BEFORE the PR was opened
- Post-PR: traces created AFTER the PR was opened
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from database.models.governance_models import AgentTrace
from database.models.metrics_models import PRLineage

_logger = logging.getLogger(__name__)


def _try_import_pr_model():
    from database.models.pr_analysis_models import PRAnalysisRun

    return PRAnalysisRun


def _pr_org_filter(PRAnalysisRun, db, org_id: int):
    """Scope PRAnalysisRun rows to an org via project_id."""
    try:
        from database.models.project_models import Project

        proj_ids = db.query(Project.id).filter(Project.org_id == org_id).scalar_subquery()
        return PRAnalysisRun.project_id.in_(proj_ids)
    except Exception:
        return False


@dataclass
class PrePRSummary:
    trace_count: int = 0
    total_spend_usd: float = 0.0
    acceptance_rate: float = 0.0
    retry_rate: float = 0.0
    intent_distribution: Dict[str, int] = field(default_factory=dict)
    avg_context_usage_pct: Optional[float] = None
    compaction_count: int = 0
    time_to_pr_hours: Optional[float] = None
    tool_usage: Dict[str, int] = field(default_factory=dict)
    session_count: int = 0


@dataclass
class PostPRSummary:
    trace_count: int = 0
    total_spend_usd: float = 0.0
    rework_ratio: float = 0.0
    intent_distribution: Dict[str, int] = field(default_factory=dict)
    review_iterations: int = 0
    time_to_merge_hours: Optional[float] = None
    post_merge_traces: int = 0
    ci_fix_traces: int = 0
    fix_pr_count: int = 0
    enhancement_pr_count: int = 0
    total_fix_cost_usd: float = 0.0
    time_to_first_fix_hours: Optional[float] = None
    fix_prs: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class PRLifecycleComparison:
    pr_number: Optional[int] = None
    branch: str = ""
    pre_pr: PrePRSummary = field(default_factory=PrePRSummary)
    post_pr: PostPRSummary = field(default_factory=PostPRSummary)
    intent_shift: Dict[str, float] = field(default_factory=dict)
    cost_split: Dict[str, float] = field(default_factory=dict)


def compute_pre_pr(
    db: Session,
    org_id: int,
    branch: str,
    pr_opened_at: datetime,
    period_start: datetime,
    period_end: datetime,
) -> PrePRSummary:
    """Compute metrics for the pre-PR phase (development before PR opens)."""
    base = db.query(AgentTrace).filter(
        AgentTrace.org_id == org_id,
        AgentTrace.branch_name == branch,
        AgentTrace.created_at < pr_opened_at,
        AgentTrace.created_at >= period_start,
    )

    traces = base.all()
    if not traces:
        return PrePRSummary()

    total_cost = sum(float(t.estimated_cost_usd or 0) for t in traces)
    retry_count = sum(1 for t in traces if t.retry_of_trace_id is not None)

    accepted_count = sum(1 for t in traces if t.generation_outcome in ("accepted", "completed"))
    outcome_count = sum(1 for t in traces if t.generation_outcome is not None) or 1

    intent_dist: Dict[str, int] = {}
    for t in traces:
        if t.prompt_intent:
            intent_dist[t.prompt_intent] = intent_dist.get(t.prompt_intent, 0) + 1

    ctx_usages = [float(t.context_usage_pct) for t in traces if t.context_usage_pct is not None]
    avg_ctx = round(sum(ctx_usages) / len(ctx_usages), 1) if ctx_usages else None

    conversations = {t.conversation_id for t in traces if t.conversation_id}

    first_trace_at = min(t.created_at for t in traces)
    # Normalize both datetimes to naive UTC before subtraction so we don't
    # get a TypeError when the DB returns naive datetimes but the caller
    # passes timezone-aware ones.
    _naive_opened = pr_opened_at.replace(tzinfo=None) if pr_opened_at.tzinfo is not None else pr_opened_at
    _naive_first = first_trace_at.replace(tzinfo=None) if first_trace_at.tzinfo is not None else first_trace_at
    time_to_pr = round((_naive_opened - _naive_first).total_seconds() / 3600, 1)

    return PrePRSummary(
        trace_count=len(traces),
        total_spend_usd=round(total_cost, 4),
        acceptance_rate=round(accepted_count / outcome_count, 3),
        retry_rate=round((retry_count / len(traces)) if traces else 0, 3),
        intent_distribution=intent_dist,
        avg_context_usage_pct=avg_ctx,
        compaction_count=sum(1 for t in traces if t.event_type in ("preCompact", "PreCompact")),
        time_to_pr_hours=time_to_pr,
        session_count=len(conversations),
    )


def compute_post_pr(
    db: Session,
    org_id: int,
    branch: str,
    pr_opened_at: datetime,
    pr_merged_at: Optional[datetime],
    period_start: datetime,
    period_end: datetime,
    pr_id: Optional[int] = None,
) -> PostPRSummary:
    """Compute metrics for the post-PR phase (review, CI fixes, post-merge)."""
    base = db.query(AgentTrace).filter(
        AgentTrace.org_id == org_id,
        AgentTrace.branch_name == branch,
        AgentTrace.created_at >= pr_opened_at,
        AgentTrace.created_at <= period_end,
    )

    traces = base.all()
    if not traces:
        return PostPRSummary()

    total_cost = sum(float(t.estimated_cost_usd or 0) for t in traces)

    intent_dist: Dict[str, int] = {}
    for t in traces:
        if t.prompt_intent:
            intent_dist[t.prompt_intent] = intent_dist.get(t.prompt_intent, 0) + 1

    post_merge = 0
    ci_fix = 0
    if pr_merged_at:
        post_merge = sum(1 for t in traces if t.created_at > pr_merged_at)
        ci_fix = sum(1 for t in traces if t.created_at > pr_merged_at and t.prompt_intent in ("fix", "debug", "test"))

    time_to_merge = None
    if pr_merged_at:
        time_to_merge = round(
            (pr_merged_at - pr_opened_at).total_seconds() / 3600,
            1,
        )

    fix_pr_count = 0
    enhancement_pr_count = 0
    total_fix_cost = 0.0
    time_to_first_fix = None
    fix_prs_list: List[Dict[str, Any]] = []

    if pr_id:
        lineage_rows = (
            db.query(PRLineage)
            .filter(
                PRLineage.parent_pr_id == pr_id,
                PRLineage.org_id == org_id,
            )
            .all()
        )
        for link in lineage_rows:
            if link.lineage_type == "fix":
                fix_pr_count += 1
            elif link.lineage_type == "enhancement":
                enhancement_pr_count += 1

            fix_prs_list.append(
                {
                    "child_pr_id": link.child_pr_id,
                    "lineage_type": link.lineage_type,
                    "detection_method": link.detection_method,
                    "confidence": float(link.confidence),
                }
            )

        if pr_merged_at and fix_pr_count > 0:
            PRAnalysisRun = _try_import_pr_model()
            first_fix = (
                db.query(func.min(PRAnalysisRun.created_at))
                .join(PRLineage, PRLineage.child_pr_id == PRAnalysisRun.id)
                .filter(
                    PRLineage.parent_pr_id == pr_id,
                    PRLineage.lineage_type == "fix",
                )
                .scalar()
            )
            if first_fix:
                time_to_first_fix = round(
                    (first_fix - pr_merged_at).total_seconds() / 3600,
                    1,
                )

    pre_count = (
        db.query(func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.branch_name == branch,
            AgentTrace.created_at < pr_opened_at,
        )
        .scalar()
        or 1
    )

    return PostPRSummary(
        trace_count=len(traces),
        total_spend_usd=round(total_cost, 4),
        rework_ratio=round(len(traces) / pre_count, 2),
        intent_distribution=intent_dist,
        time_to_merge_hours=time_to_merge,
        post_merge_traces=post_merge,
        ci_fix_traces=ci_fix,
        fix_pr_count=fix_pr_count,
        enhancement_pr_count=enhancement_pr_count,
        total_fix_cost_usd=round(total_fix_cost, 4),
        time_to_first_fix_hours=time_to_first_fix,
        fix_prs=fix_prs_list,
    )


def compute_pr_lifecycle(
    db: Session,
    org_id: int,
    pr_number_or_branch: str | int,
    period_start: datetime,
    period_end: datetime,
) -> Optional[PRLifecycleComparison]:
    """Full lifecycle comparison for a PR identified by number or branch."""
    PRAnalysisRun = _try_import_pr_model()

    if isinstance(pr_number_or_branch, int):
        pr_run = (
            db.query(PRAnalysisRun)
            .filter(
                _pr_org_filter(PRAnalysisRun, db, org_id),
                PRAnalysisRun.pr_number == pr_number_or_branch,
            )
            .first()
        )
    else:
        pr_run = (
            db.query(PRAnalysisRun)
            .filter(
                _pr_org_filter(PRAnalysisRun, db, org_id),
                PRAnalysisRun.source_branch == pr_number_or_branch,
            )
            .order_by(PRAnalysisRun.created_at.desc())
            .first()
        )

    if not pr_run:
        _logger.info(
            "compute_pr_lifecycle: no PR found for org=%s key=%s",
            org_id,
            pr_number_or_branch,
        )
        return None

    branch = pr_run.source_branch
    if not branch:
        return None

    pr_opened_at = pr_run.created_at
    pr_merged_at = (
        pr_run.updated_at if hasattr(pr_run, "status") and getattr(pr_run, "status", None) == "merged" else None
    )

    pre = compute_pre_pr(
        db,
        org_id,
        branch,
        pr_opened_at,
        period_start,
        period_end,
    )
    post = compute_post_pr(
        db,
        org_id,
        branch,
        pr_opened_at,
        pr_merged_at,
        period_start,
        period_end,
        pr_id=pr_run.id,
    )

    all_intents = set(pre.intent_distribution.keys()) | set(post.intent_distribution.keys())
    pre_total = pre.trace_count or 1
    post_total = post.trace_count or 1
    intent_shift = {}
    for intent in all_intents:
        pre_pct = pre.intent_distribution.get(intent, 0) / pre_total
        post_pct = post.intent_distribution.get(intent, 0) / post_total
        intent_shift[intent] = round(post_pct - pre_pct, 3)

    return PRLifecycleComparison(
        pr_number=getattr(pr_run, "pr_number", None),
        branch=branch,
        pre_pr=pre,
        post_pr=post,
        intent_shift=intent_shift,
        cost_split={
            "pre_pr": pre.total_spend_usd,
            "post_pr": post.total_spend_usd,
        },
    )
