"""PR Lineage Service -- post-merge fix chain and enhancement tracking.

Connects fix PRs and enhancement PRs back to the original feature PR,
regardless of whether the developer used IDE/AI traces or not.

Three detection layers (tried in order, first match wins):
1. IDE traces: agent_traces.branch_name -> feature_tag -> original PR
2. PR metadata: PR body references ("Fixes #N"), branch naming, commit messages
3. Diff overlap: >50% file overlap with recent merged PRs

Classification:
- fix: same files/lines touched, fix-related signals
- enhancement: new files/functions, feature-related signals
- followup: ambiguous, related but neither pure fix nor enhancement
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from database.models.governance_models import AgentTrace
from database.models.metrics_models import PRLineage

_logger = logging.getLogger(__name__)

PR_REFERENCE_PATTERNS = [
    re.compile(r"[Ff]ix(?:es|ed)?\s+#(\d+)"),
    re.compile(r"[Cc]loses?\s+#(\d+)"),
    re.compile(r"[Rr]elated\s+to\s+#(\d+)"),
    re.compile(r"[Rr]esolves?\s+#(\d+)"),
    re.compile(r"[Cc]aused\s+by\s+#(\d+)"),
    re.compile(r"[Rr]egression\s+(?:from|in)\s+#(\d+)"),
]

BRANCH_FIX_PATTERNS = [
    re.compile(r"^(?:fix|bugfix|hotfix)/([A-Z]+-\d+)"),
    re.compile(r"^(?:fix|bugfix|hotfix)/(.+)"),
]

FIX_SIGNALS = {
    "branch_prefix": ["fix/", "bugfix/", "hotfix/", "patch/"],
    "title_keywords": [
        "fix",
        "bug",
        "patch",
        "hotfix",
        "regression",
        "crash",
        "broken",
    ],
    "commit_keywords": ["fix", "bug", "patch", "revert", "repair"],
}

ENHANCEMENT_SIGNALS = {
    "branch_prefix": ["feature/", "feat/", "enhance/", "add/"],
    "title_keywords": [
        "add",
        "enhance",
        "extend",
        "improve",
        "new",
        "feature",
        "support",
    ],
    "commit_keywords": ["add", "feat", "enhance", "implement", "introduce"],
}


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
class LineageLink:
    child_pr_id: int
    parent_pr_id: int
    lineage_type: str = "followup"
    detection_method: str = "unknown"
    confidence: float = 0.5
    parent_feature_tag: Optional[str] = None
    child_feature_tag: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)


# ── Layer 1: IDE Trace Correlation ───────────────────────────────────────


def _detect_via_ide_traces(
    db: Session,
    org_id: int,
    child_pr_branch: str,
    child_pr_id: int,
) -> Optional[LineageLink]:
    """If agent_traces exist on the child PR's branch, extract feature_tag
    and find the original PR with the same feature_tag.

    This only works when the developer used an AI IDE with hooks active.
    """
    PRAnalysisRun = _try_import_pr_model()

    feature_tag = (
        db.query(AgentTrace.feature_tag)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.branch_name == child_pr_branch,
            AgentTrace.feature_tag.isnot(None),
        )
        .order_by(AgentTrace.created_at.desc())
        .limit(1)
        .scalar()
    )

    if not feature_tag:
        return None

    parent_pr = (
        db.query(PRAnalysisRun)
        .filter(
            _pr_org_filter(PRAnalysisRun, db, org_id),
            PRAnalysisRun.id != child_pr_id,
            PRAnalysisRun.source_branch.in_(
                db.query(AgentTrace.branch_name)
                .filter(
                    AgentTrace.org_id == org_id,
                    AgentTrace.feature_tag == feature_tag,
                )
                .distinct()
            ),
        )
        .order_by(PRAnalysisRun.created_at.desc())
        .first()
    )

    if not parent_pr:
        return None

    return LineageLink(
        child_pr_id=child_pr_id,
        parent_pr_id=parent_pr.id,
        detection_method="ide_traces",
        confidence=0.9,
        parent_feature_tag=feature_tag,
        child_feature_tag=feature_tag,
        details={
            "matched_feature_tag": feature_tag,
            "branch": child_pr_branch,
        },
    )


# ── Layer 2: PR Metadata Correlation ─────────────────────────────────────


def _detect_via_pr_metadata(
    db: Session,
    org_id: int,
    child_pr_id: int,
    pr_title: str,
    pr_body: str,
    branch_name: str,
    commit_messages: List[str],
) -> Optional[LineageLink]:
    """Parse PR body, title, branch name, and commit messages
    for references."""
    PRAnalysisRun = _try_import_pr_model()

    text_to_search = f"{pr_title} {pr_body} {' '.join(commit_messages)}"
    for pattern in PR_REFERENCE_PATTERNS:
        match = pattern.search(text_to_search)
        if match:
            ref_number = int(match.group(1))
            parent_pr = (
                db.query(PRAnalysisRun)
                .filter(
                    _pr_org_filter(PRAnalysisRun, db, org_id),
                    PRAnalysisRun.pr_number == ref_number,
                )
                .first()
            )
            if parent_pr and parent_pr.id != child_pr_id:
                parent_feature = _get_feature_tag_for_pr(db, org_id, parent_pr)
                return LineageLink(
                    child_pr_id=child_pr_id,
                    parent_pr_id=parent_pr.id,
                    detection_method="pr_reference",
                    confidence=1.0,
                    parent_feature_tag=parent_feature,
                    details={
                        "reference_pattern": pattern.pattern,
                        "referenced_pr": ref_number,
                    },
                )

    for pattern in BRANCH_FIX_PATTERNS:
        match = pattern.match(branch_name)
        if match:
            ticket_or_name = match.group(1)
            parent_pr = (
                db.query(PRAnalysisRun)
                .filter(
                    _pr_org_filter(PRAnalysisRun, db, org_id),
                    PRAnalysisRun.id != child_pr_id,
                    PRAnalysisRun.source_branch.contains(ticket_or_name),
                )
                .order_by(PRAnalysisRun.created_at.desc())
                .first()
            )
            if parent_pr:
                parent_feature = _get_feature_tag_for_pr(db, org_id, parent_pr)
                return LineageLink(
                    child_pr_id=child_pr_id,
                    parent_pr_id=parent_pr.id,
                    detection_method="branch_name",
                    confidence=0.8,
                    parent_feature_tag=parent_feature,
                    details={
                        "branch_pattern": pattern.pattern,
                        "extracted_key": ticket_or_name,
                    },
                )

    return None


# ── Layer 3: Diff Overlap Correlation ────────────────────────────────────


def _detect_via_diff_overlap(
    db: Session,
    org_id: int,
    child_pr_id: int,
    child_files_changed: List[str],
    lookback_days: int = 30,
) -> Optional[LineageLink]:
    """Compare files changed in this PR against recently merged PRs.

    If >50% file overlap, suggest lineage link.
    """
    if not child_files_changed:
        return None

    PRAnalysisRun = _try_import_pr_model()

    cutoff = datetime.utcnow() - timedelta(days=lookback_days)

    recent_prs = (
        db.query(PRAnalysisRun)
        .filter(
            _pr_org_filter(PRAnalysisRun, db, org_id),
            PRAnalysisRun.id != child_pr_id,
            PRAnalysisRun.created_at >= cutoff,
        )
        .order_by(PRAnalysisRun.created_at.desc())
        .limit(100)
        .all()
    )

    child_set = set(child_files_changed)
    best_match: Optional[Tuple[int, float, str]] = None
    best_overlap = 0.0

    for pr in recent_prs:
        parent_files = _get_pr_files(db, org_id, pr)
        if not parent_files:
            continue

        parent_set = set(parent_files)
        intersection = child_set & parent_set
        overlap = len(intersection) / len(child_set) if child_set else 0

        if overlap > 0.5 and overlap > best_overlap:
            best_overlap = overlap
            parent_feature = _get_feature_tag_for_pr(db, org_id, pr)
            best_match = (pr.id, overlap, parent_feature or "")

    if not best_match:
        return None

    confidence = min(0.5 + (best_overlap - 0.5) * 0.4, 0.7)

    return LineageLink(
        child_pr_id=child_pr_id,
        parent_pr_id=best_match[0],
        detection_method="diff_overlap",
        confidence=round(confidence, 2),
        parent_feature_tag=best_match[2] or None,
        details={"overlap_score": round(best_overlap, 3)},
    )


# ── Fix vs Enhancement Classification ───────────────────────────────────


def _classify_lineage_type(
    pr_title: str,
    branch_name: str,
    commit_messages: List[str],
    child_files: List[str],
    parent_files: List[str],
) -> str:
    """Classify whether this PR is a fix, enhancement, or followup."""
    title_lower = pr_title.lower()
    branch_lower = branch_name.lower()
    commits_lower = " ".join(commit_messages).lower()

    fix_score = 0
    enhancement_score = 0

    for prefix in FIX_SIGNALS["branch_prefix"]:
        if branch_lower.startswith(prefix):
            fix_score += 2
            break

    for kw in FIX_SIGNALS["title_keywords"]:
        if kw in title_lower:
            fix_score += 1

    for kw in FIX_SIGNALS["commit_keywords"]:
        if kw in commits_lower:
            fix_score += 1

    for prefix in ENHANCEMENT_SIGNALS["branch_prefix"]:
        if branch_lower.startswith(prefix):
            enhancement_score += 2
            break

    for kw in ENHANCEMENT_SIGNALS["title_keywords"]:
        if kw in title_lower:
            enhancement_score += 1

    for kw in ENHANCEMENT_SIGNALS["commit_keywords"]:
        if kw in commits_lower:
            enhancement_score += 1

    if parent_files and child_files:
        child_set = set(child_files)
        parent_set = set(parent_files)
        overlap = len(child_set & parent_set) / len(child_set) if child_set else 0
        new_files = len(child_set - parent_set) / len(child_set) if child_set else 0

        if overlap > 0.7:
            fix_score += 2
        if new_files > 0.5:
            enhancement_score += 2

    if fix_score > enhancement_score:
        return "fix"
    elif enhancement_score > fix_score:
        return "enhancement"
    return "followup"


# ── Helper functions ─────────────────────────────────────────────────────


def _get_feature_tag_for_pr(
    db: Session,
    org_id: int,
    pr,
) -> Optional[str]:
    """Get the feature tag associated with a PR via its branch traces."""
    branch = getattr(pr, "source_branch", None)
    if not branch:
        return None

    return (
        db.query(AgentTrace.feature_tag)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.branch_name == branch,
            AgentTrace.feature_tag.isnot(None),
        )
        .order_by(AgentTrace.created_at.desc())
        .limit(1)
        .scalar()
    )


def _get_pr_files(db: Session, org_id: int, pr) -> List[str]:
    """Get files associated with a PR from code attributions
    or trace relationships."""
    from database.models.metrics_models import CodeAttribution

    pr_number = getattr(pr, "pr_number", None)
    if not pr_number:
        return []

    rows = (
        db.query(CodeAttribution.file_path)
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.pr_number == pr_number,
        )
        .distinct()
        .all()
    )
    return [r[0] for r in rows]


def _get_parent_files(
    db: Session,
    org_id: int,
    parent_pr_id: int,
) -> List[str]:
    """Get files for a parent PR."""
    PRAnalysisRun = _try_import_pr_model()
    pr = db.query(PRAnalysisRun).get(parent_pr_id)
    if not pr:
        return []
    return _get_pr_files(db, org_id, pr)


def _persist_lineage(
    db: Session,
    org_id: int,
    link: LineageLink,
) -> Optional[PRLineage]:
    """Write a LineageLink to the pr_lineage table (upsert-safe)."""
    existing = (
        db.query(PRLineage)
        .filter(
            PRLineage.child_pr_id == link.child_pr_id,
            PRLineage.parent_pr_id == link.parent_pr_id,
        )
        .first()
    )
    if existing:
        if link.confidence > float(existing.confidence):
            existing.lineage_type = link.lineage_type
            existing.detection_method = link.detection_method
            existing.confidence = link.confidence
            existing.parent_feature_tag = link.parent_feature_tag
            existing.child_feature_tag = link.child_feature_tag
            existing.details_json = link.details
            _logger.info(
                "pr_lineage.updated: child=%s parent=%s method=%s conf=%.2f",
                link.child_pr_id,
                link.parent_pr_id,
                link.detection_method,
                link.confidence,
            )
        return existing

    row = PRLineage(
        org_id=org_id,
        child_pr_id=link.child_pr_id,
        parent_pr_id=link.parent_pr_id,
        lineage_type=link.lineage_type,
        detection_method=link.detection_method,
        confidence=link.confidence,
        parent_feature_tag=link.parent_feature_tag,
        child_feature_tag=link.child_feature_tag,
        details_json=link.details,
    )
    db.add(row)
    _logger.info(
        "pr_lineage.created: child=%s parent=%s type=%s method=%s conf=%.2f",
        link.child_pr_id,
        link.parent_pr_id,
        link.lineage_type,
        link.detection_method,
        link.confidence,
    )
    return row


# ── Main Entry Points ────────────────────────────────────────────────────


def build_lineage(
    db: Session,
    org_id: int,
    child_pr_id: int,
    pr_title: str,
    pr_body: str,
    branch_name: str,
    commit_messages: Optional[List[str]] = None,
    files_changed: Optional[List[str]] = None,
) -> Optional[LineageLink]:
    """Try all 3 detection layers in order. First match wins.

    Called from:
    1. PR opened webhook (eager detection)
    2. PR merged webhook (re-evaluate with full context)
    3. Celery periodic task (backfill for older PRs)
    """
    commit_messages = commit_messages or []
    files_changed = files_changed or []

    link = _detect_via_ide_traces(db, org_id, branch_name, child_pr_id)
    if not link:
        link = _detect_via_pr_metadata(
            db,
            org_id,
            child_pr_id,
            pr_title,
            pr_body,
            branch_name,
            commit_messages,
        )
    if not link:
        link = _detect_via_diff_overlap(db, org_id, child_pr_id, files_changed)

    if link:
        parent_files = _get_parent_files(db, org_id, link.parent_pr_id)
        link.lineage_type = _classify_lineage_type(
            pr_title,
            branch_name,
            commit_messages,
            files_changed,
            parent_files,
        )
        if link.lineage_type == "enhancement" and not link.child_feature_tag:
            from services.metrics.feature_tagger import extract as extract_tag

            link.child_feature_tag = extract_tag(branch_name)
        elif link.lineage_type == "fix":
            link.child_feature_tag = link.parent_feature_tag

        _persist_lineage(db, org_id, link)

    return link


def get_feature_lineage_chain(
    db: Session,
    org_id: int,
    feature_tag: str,
) -> List[Dict[str, Any]]:
    """Return the full lineage chain for a feature."""
    PRAnalysisRun = _try_import_pr_model()

    rows = (
        db.query(PRLineage)
        .filter(
            PRLineage.org_id == org_id,
            PRLineage.parent_feature_tag == feature_tag,
        )
        .order_by(PRLineage.created_at)
        .all()
    )

    chain: List[Dict[str, Any]] = []
    for r in rows:
        child_pr = db.query(PRAnalysisRun).get(r.child_pr_id)
        chain.append(
            {
                "child_pr_id": r.child_pr_id,
                "child_pr_number": (getattr(child_pr, "pr_number", None) if child_pr else None),
                "parent_pr_id": r.parent_pr_id,
                "lineage_type": r.lineage_type,
                "detection_method": r.detection_method,
                "confidence": float(r.confidence),
                "child_feature_tag": r.child_feature_tag,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "details": r.details_json,
            }
        )

    return chain


def get_pr_descendants(
    db: Session,
    org_id: int,
    parent_pr_id: int,
) -> List[Dict[str, Any]]:
    """Return all child PRs (fixes + enhancements) spawned from a parent PR."""
    PRAnalysisRun = _try_import_pr_model()

    rows = (
        db.query(PRLineage)
        .filter(
            PRLineage.org_id == org_id,
            PRLineage.parent_pr_id == parent_pr_id,
        )
        .order_by(PRLineage.created_at)
        .all()
    )

    descendants: List[Dict[str, Any]] = []
    for r in rows:
        child_pr = db.query(PRAnalysisRun).get(r.child_pr_id)
        descendants.append(
            {
                "child_pr_id": r.child_pr_id,
                "child_pr_number": (getattr(child_pr, "pr_number", None) if child_pr else None),
                "lineage_type": r.lineage_type,
                "detection_method": r.detection_method,
                "confidence": float(r.confidence),
                "child_feature_tag": r.child_feature_tag,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )

    return descendants


def compute_total_feature_cost(
    db: Session,
    org_id: int,
    feature_tag: str,
) -> Dict[str, Any]:
    """Compute true total cost of ownership for a feature."""
    original_cost = (
        db.query(func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.feature_tag == feature_tag,
        )
        .scalar()
        or 0
    )

    fix_links = (
        db.query(PRLineage)
        .filter(
            PRLineage.org_id == org_id,
            PRLineage.parent_feature_tag == feature_tag,
            PRLineage.lineage_type == "fix",
        )
        .all()
    )

    enhancement_links = (
        db.query(PRLineage)
        .filter(
            PRLineage.org_id == org_id,
            PRLineage.parent_feature_tag == feature_tag,
            PRLineage.lineage_type == "enhancement",
        )
        .all()
    )

    fix_cost = 0.0
    for link in fix_links:
        child_tag = link.child_feature_tag or feature_tag
        cost = (
            db.query(func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0))
            .filter(
                AgentTrace.org_id == org_id,
                AgentTrace.feature_tag == child_tag,
            )
            .scalar()
            or 0
        )
        fix_cost += float(cost)

    enh_cost = 0.0
    for link in enhancement_links:
        if link.child_feature_tag:
            cost = (
                db.query(func.coalesce(func.sum(AgentTrace.estimated_cost_usd), 0))
                .filter(
                    AgentTrace.org_id == org_id,
                    AgentTrace.feature_tag == link.child_feature_tag,
                )
                .scalar()
                or 0
            )
            enh_cost += float(cost)

    PRAnalysisRun = _try_import_pr_model()
    time_to_first_fix = None
    if fix_links:
        parent_pr = db.query(PRAnalysisRun).filter(PRAnalysisRun.id == fix_links[0].parent_pr_id).first()
        first_fix_pr = db.query(PRAnalysisRun).filter(PRAnalysisRun.id == fix_links[0].child_pr_id).first()
        if parent_pr and first_fix_pr:
            delta = (first_fix_pr.created_at - parent_pr.created_at).total_seconds() / 3600
            time_to_first_fix = round(delta, 1)

    return {
        "feature_tag": feature_tag,
        "original_cost_usd": round(float(original_cost), 4),
        "fix_cost_usd": round(fix_cost, 4),
        "enhancement_cost_usd": round(enh_cost, 4),
        "total_cost_usd": round(float(original_cost) + fix_cost + enh_cost, 4),
        "fix_count": len(fix_links),
        "enhancement_count": len(enhancement_links),
        "time_to_first_fix_hours": time_to_first_fix,
    }
