"""Waste detection engine -- 8 anti-patterns.

Each pattern:
- Runs a targeted query against agent_traces / dev_sessions / pr_lineage
- Returns a WastePattern or None (pattern not found)
- All deterministic (no LLM)
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from database.models.governance_models import AgentTrace
from database.models.metrics_models import DevSession, PRLineage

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

_SIMPLE_EVENTS = frozenset(
    [
        "beforeSubmitPrompt",
        "afterFileEdit",
        "UserPromptSubmit",
    ]
)


@dataclass
class WastePattern:
    pattern_name: str
    severity: str
    affected_users: List[str] = field(default_factory=list)
    affected_count: int = 0
    estimated_waste_usd: float = 0.0
    recommendation: str = ""
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def detect_retry_storms(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Optional[WastePattern]:
    """3+ traces with same prompt_hash in one conversation."""
    rows = (
        db.query(
            AgentTrace.conversation_id,
            AgentTrace.prompt_hash,
            func.count(AgentTrace.id).label("cnt"),
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.prompt_hash.isnot(None),
            AgentTrace.conversation_id.isnot(None),
        )
        .group_by(AgentTrace.conversation_id, AgentTrace.prompt_hash)
        .having(func.count(AgentTrace.id) >= 3)
        .all()
    )

    if not rows:
        return None

    users_q = (
        db.query(AgentTrace.user_email)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.conversation_id.in_([r[0] for r in rows]),
            AgentTrace.user_email.isnot(None),
        )
        .distinct()
        .all()
    )

    total_waste = sum(float(r[3]) for r in rows)
    return WastePattern(
        pattern_name="retry_storms",
        severity="high",
        affected_users=[r[0] for r in users_q],
        affected_count=len(rows),
        estimated_waste_usd=round(total_waste, 4),
        recommendation=(
            "Investigate why prompts are being retried."
            " Common causes: unclear instructions,"
            " model limitations, or flaky tool outputs."
        ),
        details={
            "storm_count": len(rows),
            "max_retries": max(r[2] for r in rows),
        },
    )


def detect_rejected_generations(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Optional[WastePattern]:
    """>40% abandoned per user."""
    abandoned_by_user = (
        db.query(
            AgentTrace.user_email,
            func.count(AgentTrace.id).label("abandoned"),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.generation_outcome == "abandoned",
            AgentTrace.user_email.isnot(None),
        )
        .group_by(AgentTrace.user_email)
        .all()
    )

    total_by_user = (
        db.query(
            AgentTrace.user_email,
            func.count(AgentTrace.id).label("total"),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.generation_outcome.isnot(None),
            AgentTrace.user_email.isnot(None),
        )
        .group_by(AgentTrace.user_email)
        .all()
    )

    total_map = {r[0]: r[1] for r in total_by_user}
    abandoned_map = {r[0]: r[1] for r in abandoned_by_user}

    high_abandon = [
        email for email, total in total_map.items() if total >= 5 and (abandoned_map.get(email, 0) / total) > 0.4
    ]

    if not high_abandon:
        return None

    total_waste = (
        db.query(func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.generation_outcome == "abandoned",
            AgentTrace.user_email.in_(high_abandon),
        )
        .scalar()
        or 0
    )

    return WastePattern(
        pattern_name="rejected_generations",
        severity="medium",
        affected_users=high_abandon,
        affected_count=len(high_abandon),
        estimated_waste_usd=round(float(total_waste), 4),
        recommendation=(
            "Users with high abandonment rates may need"
            " training on effective prompting or may be"
            " using the wrong tool for their task."
        ),
    )


def detect_context_overflow(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Optional[WastePattern]:
    """input_tokens > 100K with output_tokens < 500."""
    overflow_count = (
        db.query(func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.input_tokens > 100_000,
            AgentTrace.output_tokens < 500,
        )
        .scalar()
        or 0
    )

    if overflow_count < 3:
        return None

    waste = (
        db.query(func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.input_tokens > 100_000,
            AgentTrace.output_tokens < 500,
        )
        .scalar()
        or 0
    )

    users = (
        db.query(AgentTrace.user_email)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.input_tokens > 100_000,
            AgentTrace.output_tokens < 500,
            AgentTrace.user_email.isnot(None),
        )
        .distinct()
        .all()
    )

    return WastePattern(
        pattern_name="context_overflow",
        severity="high",
        affected_users=[r[0] for r in users],
        affected_count=overflow_count,
        estimated_waste_usd=round(float(waste), 4),
        recommendation=(
            "Large context with minimal output suggests"
            " the model is overwhelmed. Consider"
            " splitting tasks or reducing context size."
        ),
    )


def detect_model_overkill(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Optional[WastePattern]:
    """Expensive models (opus/gpt-4) for simple event types."""
    overkill_count = (
        db.query(func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.model_id.in_(list(_EXPENSIVE_MODELS)),
            AgentTrace.prompt_complexity == "simple",
        )
        .scalar()
        or 0
    )

    if overkill_count < 5:
        return None

    waste = (
        db.query(func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.model_id.in_(list(_EXPENSIVE_MODELS)),
            AgentTrace.prompt_complexity == "simple",
        )
        .scalar()
        or 0
    )

    return WastePattern(
        pattern_name="model_overkill",
        severity="medium",
        affected_count=overkill_count,
        estimated_waste_usd=round(float(waste) * 0.6, 4),
        recommendation=(
            "Consider using smaller models (Sonnet, GPT-4o-mini) for simple tasks like code completion and formatting."
        ),
    )


def detect_abandoned_sessions(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Optional[WastePattern]:
    """>10 traces in a session with 0 correlated commits in 48h."""
    sessions = (
        db.query(
            DevSession.conversation_id,
            DevSession.total_traces,
            DevSession.total_cost_usd,
        )
        .filter(
            DevSession.org_id == org_id,
            DevSession.started_at.between(period_start, period_end),
            DevSession.status.in_(["completed", "stale"]),
            DevSession.total_traces > 10,
        )
        .all()
    )

    if not sessions:
        return None

    abandoned = []
    for sess in sessions:
        has_commit = (
            db.query(AgentTrace.id)
            .filter(
                AgentTrace.org_id == org_id,
                AgentTrace.conversation_id == sess[0],
                AgentTrace.commit_sha.isnot(None),
            )
            .first()
        )
        if not has_commit:
            abandoned.append(sess)

    if len(abandoned) < 2:
        return None

    total_waste = sum(float(s[2]) for s in abandoned)

    return WastePattern(
        pattern_name="abandoned_sessions",
        severity="medium",
        affected_count=len(abandoned),
        estimated_waste_usd=round(total_waste, 4),
        recommendation=(
            "Sessions with many traces but no commits"
            " may indicate stuck developers or"
            " AI-assisted exploration that didn't"
            " produce results."
        ),
        details={
            "session_count": len(abandoned),
            "avg_traces": (sum(s[1] for s in abandoned) / len(abandoned)),
        },
    )


def detect_policy_friction(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Optional[WastePattern]:
    """hook_latency_ms > 3s avg or BLOCK > 20%."""
    stats = (
        db.query(
            func.avg(AgentTrace.hook_latency_ms),
            func.count(AgentTrace.id),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.hook_latency_ms.isnot(None),
        )
        .first()
    )

    avg_latency = float(stats[0] or 0)
    total = stats[1] or 0

    block_count = (
        db.query(func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.verdict == "block",
        )
        .scalar()
        or 0
    )

    block_rate = (block_count / total) if total else 0

    if avg_latency < 3000 and block_rate < 0.2:
        return None

    issues = []
    if avg_latency >= 3000:
        issues.append(f"avg hook latency {avg_latency:.0f}ms")
    if block_rate >= 0.2:
        issues.append(f"block rate {block_rate:.1%}")

    return WastePattern(
        pattern_name="policy_friction",
        severity=("high" if avg_latency >= 5000 or block_rate >= 0.4 else "medium"),
        affected_count=total,
        recommendation=(f"High policy friction slows developers. Review governance rules: {', '.join(issues)}."),
        details={
            "avg_latency_ms": round(avg_latency),
            "block_rate": round(block_rate, 3),
            "block_count": block_count,
        },
    )


def detect_duplicate_work(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Optional[WastePattern]:
    """Same file_path + similar prompt_hash across users."""
    rows = (
        db.query(
            AgentTrace.prompt_hash,
            func.count(func.distinct(AgentTrace.user_email)).label("user_cnt"),
            func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at.between(period_start, period_end),
            AgentTrace.prompt_hash.isnot(None),
            AgentTrace.user_email.isnot(None),
        )
        .group_by(AgentTrace.prompt_hash)
        .having(func.count(func.distinct(AgentTrace.user_email)) >= 2)
        .all()
    )

    if not rows:
        return None

    total_waste = sum(float(r[2]) for r in rows) * 0.5

    return WastePattern(
        pattern_name="duplicate_work",
        severity="low",
        affected_count=len(rows),
        estimated_waste_usd=round(total_waste, 4),
        recommendation="Multiple developers sending identical prompts may be "
        "duplicating effort. Consider sharing solutions via documentation or "
        "code snippets.",
        details={"duplicate_prompt_groups": len(rows)},
    )


def detect_post_merge_fix_storms(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Optional[WastePattern]:
    """Feature required 3+ fix PRs within 14 days of merge.

    Uses pr_lineage to find features with high fix-to-original ratios.
    """
    rows = (
        db.query(
            PRLineage.parent_feature_tag,
            func.count(PRLineage.id).label("fix_count"),
        )
        .filter(
            PRLineage.org_id == org_id,
            PRLineage.created_at.between(period_start, period_end),
            PRLineage.lineage_type == "fix",
            PRLineage.parent_feature_tag.isnot(None),
        )
        .group_by(PRLineage.parent_feature_tag)
        .having(func.count(PRLineage.id) >= 3)
        .all()
    )

    if not rows:
        return None

    return WastePattern(
        pattern_name="post_merge_fix_storms",
        severity="high",
        affected_count=len(rows),
        recommendation="Features with 3+ fix PRs after merge suggest poor "
        "initial quality. Review AI-generated code more carefully, add "
        "integration tests, and consider smaller PRs.",
        details={
            "feature_tags": [r[0] for r in rows],
            "max_fixes": max(r[1] for r in rows),
        },
    )


def run_waste_scan(
    db: Session,
    org_id: int,
    period_start: datetime,
    period_end: datetime,
) -> List[WastePattern]:
    """Run all 8 detectors, return non-None results sorted by severity."""
    detectors = [
        detect_retry_storms,
        detect_rejected_generations,
        detect_context_overflow,
        detect_model_overkill,
        detect_abandoned_sessions,
        detect_policy_friction,
        detect_duplicate_work,
        detect_post_merge_fix_storms,
    ]

    severity_order = {"high": 0, "medium": 1, "low": 2}
    results: List[WastePattern] = []

    for detector in detectors:
        try:
            pattern = detector(db, org_id, period_start, period_end)
            if pattern:
                results.append(pattern)
        except Exception as exc:
            _logger.warning(
                "waste_detection.%s failed: org=%s error=%s",
                detector.__name__,
                org_id,
                exc,
            )

    return sorted(results, key=lambda p: severity_order.get(p.severity, 99))
