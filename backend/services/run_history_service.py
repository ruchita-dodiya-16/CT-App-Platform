"""Run History Service.

Provides optimized, org-scoped queries for the unified project Runs tab:
PR analysis runs (PRAnalysisRun) and baseline analysis runs
(BaselineAnalysisRun) presented as a normalized list with severity
chips, timing, and trend data.

All methods are stateless @staticmethod — same pattern as PRAnalysisService.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, literal_column, text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Severity helpers
# ---------------------------------------------------------------------------

_EMPTY_SEVERITY: Dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0}


def _extract_severity_from_drift(drift_json: Optional[dict]) -> Dict[str, int]:
    """Pull net-positive severity additions from drift_json for per-row display.

    Uses max(0, …) so individual run rows show only introductions (never
    negative counts) — mitigations are surfaced via the separate
    ``added_count`` / ``mitigated_count`` fields on each PR row.

    drift_json schema (from DriftResult.to_dict()):
        { "severity_delta": {"critical": 0, "high": 0, "medium": 0, "low": 0}, ... }
    """
    if not drift_json:
        return dict(_EMPTY_SEVERITY)
    delta = drift_json.get("severity_delta") or {}
    return {
        "critical": max(0, int(delta.get("critical", 0))),
        "high": max(0, int(delta.get("high", 0))),
        "medium": max(0, int(delta.get("medium", 0))),
        "low": max(0, int(delta.get("low", 0))),
    }


def _extract_severity_signed_delta(drift_json: Optional[dict]) -> Dict[str, int]:
    """Signed severity delta for aggregate totals — negatives represent remediations.

    Used only in get_runs_summary so that mitigated findings are correctly
    subtracted from the running total rather than silently ignored.
    """
    if not drift_json:
        return dict(_EMPTY_SEVERITY)
    delta = drift_json.get("severity_delta") or {}
    return {
        "critical": int(delta.get("critical", 0)),
        "high": int(delta.get("high", 0)),
        "medium": int(delta.get("medium", 0)),
        "low": int(delta.get("low", 0)),
    }


def _count_severity_from_findings(findings: Optional[list]) -> Dict[str, int]:
    """Count findings by severity from a finding list."""
    counts = dict(_EMPTY_SEVERITY)
    if not isinstance(findings, list):
        return counts
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        sev = str(finding.get("severity", "")).lower()
        if sev in counts:
            counts[sev] += 1
    return counts


def _extract_pr_finding_counts(drift_json: Optional[dict]) -> Dict[str, int]:
    """Count added, modified, and mitigated findings directly from finding lists.

    Provides explicit counts for each PR row so the UI can display
    '3 new · 1 remediated' instead of a misleading combined total.
    """
    if not drift_json:
        return {"added": 0, "modified": 0, "mitigated": 0, "net": 0}

    added = drift_json.get("added_findings") or drift_json.get("new_findings") or []
    modified = drift_json.get("modified_findings") or []
    mitigated = drift_json.get("mitigated_findings") or []

    added_count = len(added) if isinstance(added, list) else int(drift_json.get("introduced_count", 0))
    modified_count = len(modified) if isinstance(modified, list) else int(drift_json.get("modified_count", 0))
    mitigated_count = len(mitigated) if isinstance(mitigated, list) else int(drift_json.get("mitigated_count", 0))

    return {
        "added": added_count,
        "modified": modified_count,
        "mitigated": mitigated_count,
        "net": added_count - mitigated_count,
    }


def _severity_from_summary_json(summary_json: Optional[dict]) -> Dict[str, int]:
    if not summary_json:
        return dict(_EMPTY_SEVERITY)
    counts = summary_json.get("severity_counts") or {}
    return {
        "critical": int(counts.get("critical", 0)),
        "high": int(counts.get("high", 0)),
        "medium": int(counts.get("medium", 0)),
        "low": int(counts.get("low", 0)),
    }


def _duration_ms(started_at: Optional[datetime], completed_at: Optional[datetime]) -> Optional[int]:
    if started_at and completed_at:
        delta = completed_at - started_at
        return max(0, int(delta.total_seconds() * 1000))
    return None


def _severity_summary_line(counts: Dict[str, int]) -> str:
    """One-line text summary of severity counts, e.g. '3 critical · 5 high'."""
    parts = []
    for sev in ("critical", "high", "medium", "low"):
        n = counts.get(sev, 0)
        if n:
            parts.append(f"{n} {sev}")
    return " · ".join(parts) if parts else "No findings"


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class RunHistoryService:
    """Stateless service for unified project run history queries."""

    @staticmethod
    def list_runs(
        session: Session,
        project_id: int,
        *,
        category: str = "all",  # "pr" | "baseline" | "all"
        q: str = "",  # free-text search on title/repo/pr_number
        statuses: List[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        sort: str = "created_at_desc",
        limit: int = 50,
        offset: int = 0,
        latest_only: bool = True,
    ) -> Dict[str, Any]:
        """Return paginated unified run list with severity chips.

        Each row is a plain dict with schema::

            {
                run_id:        int,
                run_type:      "pr" | "baseline",
                status:        str,
                started_at:    str | None,   # ISO-8601
                completed_at:  str | None,
                duration_ms:   int | None,
                summary_line:  str,
                severity_counts: {critical, high, medium, low},
                # PR-only:
                pr_number:     int | None,
                pr_title:      str | None,
                pr_author:     str | None,
                repo_full_name:str | None,
                pr_url:        str | None,
                recommendation_action: str | None,
                # Baseline-only:
                base_branch:   str | None,
                error_message: str | None,
            }
        """
        from database.models.baseline_run_models import BaselineAnalysisRun
        from database.models.pr_analysis_models import PRAnalysisRun, PRAnalysisRunStatus
        from database.models.threat_model_models import PRThreatAssessment
        from services.pr_analysis_service import (
            derive_analysis_quality,
            latest_run_sequence_subquery,
            pr_analysis_artifact_exists,
        )

        rows: List[Dict[str, Any]] = []

        include_pr = category in ("pr", "all")
        include_baseline = category in ("baseline", "all")

        # ── PR runs ────────────────────────────────────────────────────────
        if include_pr:
            q_pr = (
                session.query(
                    PRAnalysisRun,
                    PRThreatAssessment.drift_json,
                    PRThreatAssessment.recommendation_action,
                )
                .outerjoin(
                    PRThreatAssessment,
                    PRAnalysisRun.assessment_id == PRThreatAssessment.id,
                )
                .filter(PRAnalysisRun.project_id == project_id)
            )
            if statuses:
                q_pr = q_pr.filter(PRAnalysisRun.status.in_(statuses))
            if date_from:
                q_pr = q_pr.filter(PRAnalysisRun.created_at >= date_from)
            if date_to:
                q_pr = q_pr.filter(PRAnalysisRun.created_at <= date_to)
            if q:
                like = f"%{q}%"
                q_pr = q_pr.filter(
                    PRAnalysisRun.pr_title.ilike(like)
                    | PRAnalysisRun.repo_full_name.ilike(like)
                    | func.cast(PRAnalysisRun.pr_number, text("text")).like(like)
                )

            pr_run_rows = q_pr.all()
            latest_sq = latest_run_sequence_subquery(project_id)
            max_seq_rows = (
                session.query(
                    PRAnalysisRun.repo_full_name,
                    PRAnalysisRun.pr_number,
                    PRAnalysisRun.run_sequence,
                )
                .join(
                    latest_sq,
                    (PRAnalysisRun.project_id == latest_sq.c.project_id)
                    & (PRAnalysisRun.repo_full_name == latest_sq.c.repo_full_name)
                    & (PRAnalysisRun.pr_number == latest_sq.c.pr_number)
                    & (PRAnalysisRun.run_sequence == latest_sq.c.max_seq),
                )
                .filter(PRAnalysisRun.project_id == project_id)
                .all()
            )
            max_seq_by_key = {(r[0], r[1]): r[2] for r in max_seq_rows}

            for run, drift_json, rec_action in pr_run_rows:
                key = (run.repo_full_name, run.pr_number)
                max_seq = max_seq_by_key.get(key, run.run_sequence)
                superseded = run.run_sequence < max_seq
                if latest_only and superseded:
                    continue

                artifact_present = pr_analysis_artifact_exists(run.project_id, run.pr_number)
                analysis_quality = derive_analysis_quality(run, artifact_present=artifact_present)
                expose_error = run.status in (
                    PRAnalysisRunStatus.FAILED.value,
                    PRAnalysisRunStatus.COMPLETED_WITH_WARNINGS.value,
                ) or (run.status == PRAnalysisRunStatus.COMPLETED.value and not artifact_present)

                sev = _extract_severity_from_drift(drift_json)
                pr_counts = _extract_pr_finding_counts(drift_json)
                rows.append(
                    {
                        "run_id": run.id,
                        "run_type": "pr",
                        "status": run.status,
                        "started_at": run.started_at.isoformat() if run.started_at else None,
                        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
                        "duration_ms": _duration_ms(run.started_at, run.completed_at),
                        "severity_counts": sev,
                        "summary_line": _severity_summary_line(sev),
                        "added_count": pr_counts["added"],
                        "modified_count": pr_counts["modified"],
                        "mitigated_count": pr_counts["mitigated"],
                        "net_finding_change": pr_counts["net"],
                        "added_severity_counts": _count_severity_from_findings(
                            (drift_json or {}).get("added_findings") or (drift_json or {}).get("new_findings") or []
                        ),
                        "mitigated_severity_counts": _count_severity_from_findings(
                            (drift_json or {}).get("mitigated_findings") or []
                        ),
                        "net_severity_delta": _extract_severity_signed_delta(drift_json),
                        "pr_number": run.pr_number,
                        "pr_title": run.pr_title,
                        "pr_author": run.pr_author,
                        "repo_full_name": run.repo_full_name,
                        "pr_url": run.pr_url,
                        "recommendation_action": rec_action,
                        "base_branch": run.base_branch,
                        "error_message": run.error_message if expose_error else None,
                        "trigger": getattr(run, "trigger", None) or "manual",
                        "run_sequence": getattr(run, "run_sequence", 1) or 1,
                        "created_at": run.created_at.isoformat() if run.created_at else None,
                        "artifact_present": artifact_present,
                        "analysis_quality": analysis_quality,
                        "superseded": superseded,
                    }
                )

        # ── Baseline runs ──────────────────────────────────────────────────
        if include_baseline:
            q_bl = session.query(BaselineAnalysisRun).filter(BaselineAnalysisRun.project_id == project_id)
            if statuses:
                q_bl = q_bl.filter(BaselineAnalysisRun.status.in_(statuses))
            if date_from:
                q_bl = q_bl.filter(BaselineAnalysisRun.created_at >= date_from)
            if date_to:
                q_bl = q_bl.filter(BaselineAnalysisRun.created_at <= date_to)
            if q:
                like = f"%{q}%"
                q_bl = q_bl.filter(
                    BaselineAnalysisRun.repo_full_name.ilike(like) | BaselineAnalysisRun.base_branch.ilike(like)
                )

            for run in q_bl.all():
                sev = _severity_from_summary_json(run.summary_json)
                _bl_quality = (run.summary_json or {}).get("quality_status") or (
                    "failed" if run.status == "failed" else "full"
                )
                rows.append(
                    {
                        "run_id": run.id,
                        "run_type": "baseline",
                        "status": run.status,
                        "started_at": run.started_at.isoformat() if run.started_at else None,
                        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
                        "duration_ms": _duration_ms(run.started_at, run.completed_at),
                        "severity_counts": sev,
                        "summary_line": _severity_summary_line(sev),
                        "pr_number": None,
                        "pr_title": None,
                        "pr_author": None,
                        "repo_full_name": run.repo_full_name,
                        "pr_url": None,
                        "recommendation_action": None,
                        "base_branch": run.base_branch,
                        "error_message": run.error_message,
                        "created_at": run.created_at.isoformat() if run.created_at else None,
                        "analysis_quality": _bl_quality,
                    }
                )

        # ── Sort ───────────────────────────────────────────────────────────
        reverse = not sort.endswith("_asc")
        sort_field = sort.replace("_desc", "").replace("_asc", "")
        rows.sort(key=lambda r: r.get(sort_field) or "", reverse=reverse)

        total = len(rows)
        page = rows[offset : offset + limit]

        return {"total": total, "runs": page, "limit": limit, "offset": offset}

    @staticmethod
    def get_runs_summary(
        session: Session,
        project_id: int,
        *,
        days: int = 30,
    ) -> Dict[str, Any]:
        """Return severity chips, counts, and a 7-day trend series.

        Trend is derived from completed PR assessments (drift_json) and
        baseline summary_json rows within the last ``days`` days.
        """
        from database.models.baseline_run_models import BaselineAnalysisRun
        from database.models.pr_analysis_models import PRAnalysisRun
        from database.models.threat_model_models import PRThreatAssessment

        since = datetime.now(timezone.utc) - timedelta(days=days)

        # ── Totals by status ───────────────────────────────────────────────
        pr_by_status: Dict[str, int] = {}
        for status, cnt in (
            session.query(PRAnalysisRun.status, func.count(PRAnalysisRun.id))
            .filter(PRAnalysisRun.project_id == project_id)
            .group_by(PRAnalysisRun.status)
            .all()
        ):
            pr_by_status[status] = cnt

        bl_by_status: Dict[str, int] = {}
        for status, cnt in (
            session.query(BaselineAnalysisRun.status, func.count(BaselineAnalysisRun.id))
            .filter(BaselineAnalysisRun.project_id == project_id)
            .group_by(BaselineAnalysisRun.status)
            .all()
        ):
            bl_by_status[status] = cnt

        # ── Severity totals: latest baseline + signed PR net changes ──────────
        #
        # Correct formula:
        #   current_total = latest_baseline_counts + sum(signed_pr_deltas)
        #
        # Previous approach (wrong):
        #   - Summed ALL baseline runs' counts (double-counted when multiple exist)
        #   - Used max(0, delta) which silently ignored remediations
        #
        severity_totals: Dict[str, int] = dict(_EMPTY_SEVERITY)

        # Step 1: Start from the LATEST completed baseline (single source of truth).
        latest_baseline = (
            session.query(BaselineAnalysisRun)
            .filter(
                BaselineAnalysisRun.project_id == project_id,
                BaselineAnalysisRun.status == "completed",
            )
            .order_by(BaselineAnalysisRun.created_at.desc())
            .first()
        )
        if latest_baseline:
            base_sev = _severity_from_summary_json(latest_baseline.summary_json)
            for k in severity_totals:
                severity_totals[k] = base_sev.get(k, 0)

        # Step 2: Apply signed net deltas from all recent PR assessments.
        # Signed (not max-0) so remediations correctly reduce the total.
        assessments = (
            session.query(PRThreatAssessment.drift_json)
            .join(PRAnalysisRun, PRAnalysisRun.assessment_id == PRThreatAssessment.id)
            .filter(
                PRAnalysisRun.project_id == project_id,
                PRAnalysisRun.status == "completed",
                PRThreatAssessment.created_at >= since,
            )
            .all()
        )
        for (drift_json,) in assessments:
            sev = _extract_severity_signed_delta(drift_json)
            for k in severity_totals:
                severity_totals[k] = max(0, severity_totals[k] + sev.get(k, 0))

        # ── 7-day daily trend ──────────────────────────────────────────────
        trend_days = 7
        trend_since = datetime.now(timezone.utc) - timedelta(days=trend_days)

        # Group completed PR assessments by day
        period = func.date_trunc(literal_column("'day'"), PRThreatAssessment.created_at)
        daily_pr = (
            session.query(period.label("day"), PRThreatAssessment.drift_json)
            .join(PRAnalysisRun, PRAnalysisRun.assessment_id == PRThreatAssessment.id)
            .filter(
                PRAnalysisRun.project_id == project_id,
                PRAnalysisRun.status == "completed",
                PRThreatAssessment.created_at >= trend_since,
            )
            .all()
        )

        # Aggregate by date string
        trend_map: Dict[str, Dict[str, int]] = {}
        for day, drift_json in daily_pr:
            day_str = day.strftime("%Y-%m-%d") if day else "unknown"
            sev = _extract_severity_from_drift(drift_json)
            bucket = trend_map.setdefault(day_str, dict(_EMPTY_SEVERITY))
            for k in bucket:
                bucket[k] += sev.get(k, 0)

        trend_7d = [{"date": d, **trend_map.get(d, dict(_EMPTY_SEVERITY))} for d in sorted(trend_map.keys())]

        return {
            "by_status": {**pr_by_status, **bl_by_status},
            "by_category": {
                "pr": sum(pr_by_status.values()),
                "baseline": sum(bl_by_status.values()),
            },
            "severity_totals": severity_totals,
            "trend_7d": trend_7d,
        }
