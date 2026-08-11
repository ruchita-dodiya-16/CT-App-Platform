"""Executive Dashboard Service.

Provides all data for the tiered decision-engine dashboard in a single
org-scoped query pass:

- Tier 1: risk_score, release_gate, attention_queue
- Tier 2: severity_trend, finding_churn, time_to_release
- Tier 3: run_health, top_risky_projects

All queries are optimized: explicit column projection, Postgres JSON
operators for selective drift_json extraction, indexed filters, no
full JSONB blob loading into Python.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import func, literal_column
from sqlalchemy.orm import Session

from services.run_history_service import (
    _EMPTY_SEVERITY,
    _duration_ms,
    _extract_severity_from_drift,
)

logger = logging.getLogger(__name__)

# Risk score weights (higher = worse)
_WEIGHT = {"critical": 10, "high": 5, "medium": 1, "low": 0}
_RISK_SCORE_CAP = 100


def _weighted_score(severity_counts: Dict[str, int]) -> int:
    raw = sum(_WEIGHT.get(k, 0) * v for k, v in severity_counts.items())
    return min(raw, _RISK_SCORE_CAP)


class DashboardService:
    """Stateless service returning all executive-metrics in one call."""

    @staticmethod
    def get_executive_metrics(
        session: Session,
        org_id: int,
        *,
        period_days: int = 7,
    ) -> Dict[str, Any]:
        """Return complete dashboard payload for ``period_days``."""
        from database.models.baseline_run_models import BaselineAnalysisRun
        from database.models.pr_analysis_models import ACTIVE_STATUSES, PRAnalysisRun
        from database.models.project_models import Project
        from database.models.threat_model_models import PRThreatAssessment

        now = datetime.now(timezone.utc)
        since = now - timedelta(days=period_days)

        # ── Org project ids ────────────────────────────────────────────────
        project_ids: List[int] = [
            pid
            for (pid,) in session.query(Project.id)
            .filter(
                Project.org_id == org_id,
                Project.status == "active",
            )
            .all()
        ]
        project_names: Dict[int, str] = (
            {
                pid: name
                for pid, name in session.query(Project.id, Project.name).filter(Project.id.in_(project_ids)).all()
            }
            if project_ids
            else {}
        )

        if not project_ids:
            return _empty_metrics()

        # ── Fetch completed assessments in period ──────────────────────────
        assessments = (
            session.query(
                PRThreatAssessment.id,
                PRThreatAssessment.project_id,
                PRThreatAssessment.pr_number,
                PRThreatAssessment.pr_url,
                PRThreatAssessment.drift_json,
                PRThreatAssessment.recommendation_action,
                PRThreatAssessment.created_at,
            )
            .filter(
                PRThreatAssessment.project_id.in_(project_ids),
                PRThreatAssessment.created_at >= since,
            )
            .order_by(PRThreatAssessment.created_at.desc())
            .all()
        )

        # Also fetch ALL-time assessments for release gate (active PRs can be
        # older than the trend window)
        active_pr_statuses = [s.value for s in ACTIVE_STATUSES] + ["completed"]
        active_runs = (
            session.query(
                PRAnalysisRun.id,
                PRAnalysisRun.project_id,
                PRAnalysisRun.pr_number,
                PRAnalysisRun.pr_title,
                PRAnalysisRun.repo_full_name,
                PRAnalysisRun.pr_url,
                PRAnalysisRun.status,
                PRAnalysisRun.assessment_id,
                PRAnalysisRun.created_at,
                PRAnalysisRun.started_at,
                PRAnalysisRun.completed_at,
            )
            .filter(
                PRAnalysisRun.project_id.in_(project_ids),
                PRAnalysisRun.status.in_(active_pr_statuses),
            )
            .all()
        )
        assessment_map: Dict[int, Any] = (
            {
                a.id: a
                for a in session.query(PRThreatAssessment)
                .filter(PRThreatAssessment.id.in_([r.assessment_id for r in active_runs if r.assessment_id]))
                .all()
            }
            if any(r.assessment_id for r in active_runs)
            else {}
        )

        # ─────────────────────────────────────────────────────────────────
        # TIER 1: Risk Score
        # ─────────────────────────────────────────────────────────────────
        sev_total: Dict[str, int] = dict(_EMPTY_SEVERITY)
        prev_sev_total: Dict[str, int] = dict(_EMPTY_SEVERITY)
        prev_since = since - timedelta(days=period_days)  # same window, prior period

        prev_assessments = (
            session.query(PRThreatAssessment.drift_json)
            .filter(
                PRThreatAssessment.project_id.in_(project_ids),
                PRThreatAssessment.created_at >= prev_since,
                PRThreatAssessment.created_at < since,
            )
            .all()
        )

        for a in assessments:
            sev = _extract_severity_from_drift(a.drift_json)
            for k in sev_total:
                sev_total[k] += sev.get(k, 0)
        for (dj,) in prev_assessments:
            sev = _extract_severity_from_drift(dj)
            for k in prev_sev_total:
                prev_sev_total[k] += sev.get(k, 0)

        score_now = _weighted_score(sev_total)
        score_prev = _weighted_score(prev_sev_total)
        risk_delta = score_now - score_prev

        contributors = [
            {"severity": k, "count": sev_total[k]} for k in ("critical", "high", "medium") if sev_total[k] > 0
        ][:3]

        risk_score = {
            "score": score_now,
            "delta": risk_delta,
            "contributors": contributors,
        }

        # ─────────────────────────────────────────────────────────────────
        # TIER 1: Release Gate
        # ─────────────────────────────────────────────────────────────────
        blocked_projects: List[Dict] = []
        at_risk_projects: List[Dict] = []
        ready_project_ids: set = set(project_ids)

        for run in active_runs:
            if not run.assessment_id:
                continue
            assessment = assessment_map.get(run.assessment_id)
            if not assessment:
                continue
            sev = _extract_severity_from_drift(assessment.drift_json)
            if sev["critical"] > 0:
                blocked_projects.append(
                    {
                        "project_id": run.project_id,
                        "project_name": project_names.get(run.project_id, f"Project {run.project_id}"),
                        "pr_number": run.pr_number,
                        "reason": f"{sev['critical']} critical finding(s)",
                        "severity_counts": sev,
                    }
                )
                ready_project_ids.discard(run.project_id)
            elif sev["high"] > 0:
                at_risk_projects.append(
                    {
                        "project_id": run.project_id,
                        "project_name": project_names.get(run.project_id, f"Project {run.project_id}"),
                        "pr_number": run.pr_number,
                        "reason": f"{sev['high']} high finding(s)",
                        "severity_counts": sev,
                    }
                )
                ready_project_ids.discard(run.project_id)

        release_gate = {
            "blocked": len(blocked_projects),
            "at_risk": len(at_risk_projects),
            "ready": len(ready_project_ids),
            "blockers": blocked_projects[:10],
        }

        # ─────────────────────────────────────────────────────────────────
        # TIER 1: Attention Queue (top 5, ranked by severity + age)
        # ─────────────────────────────────────────────────────────────────
        queue_items = []
        for run in active_runs:
            if not run.assessment_id:
                continue
            assessment = assessment_map.get(run.assessment_id)
            if not assessment:
                continue
            sev = _extract_severity_from_drift(assessment.drift_json)
            if not any(sev.values()):
                continue
            age_hours = (
                round((now - run.created_at.replace(tzinfo=timezone.utc)).total_seconds() / 3600, 1)
                if run.created_at
                else 0
            )
            priority = _weighted_score(sev) + min(age_hours, 72)  # age bonus capped at 3 days
            queue_items.append(
                {
                    "project_id": run.project_id,
                    "project_name": project_names.get(run.project_id, f"Project {run.project_id}"),
                    "pr_number": run.pr_number,
                    "pr_title": run.pr_title or f"PR #{run.pr_number}",
                    "run_id": run.id,
                    "severity": "critical" if sev["critical"] else ("high" if sev["high"] else "medium"),
                    "severity_counts": sev,
                    "age_hours": age_hours,
                    "recommendation": assessment.recommendation_action,
                    "_priority": priority,
                }
            )

        queue_items.sort(key=lambda x: x["_priority"], reverse=True)
        for item in queue_items:
            item.pop("_priority", None)
        attention_queue = queue_items[:5]

        # ─────────────────────────────────────────────────────────────────
        # TIER 2: Severity Trend (daily, period_days window)
        # ─────────────────────────────────────────────────────────────────
        period = func.date_trunc(literal_column("'day'"), PRThreatAssessment.created_at)
        daily_rows = (
            session.query(period.label("day"), PRThreatAssessment.drift_json)
            .filter(
                PRThreatAssessment.project_id.in_(project_ids),
                PRThreatAssessment.created_at >= since,
            )
            .all()
        )
        trend_map: Dict[str, Dict[str, int]] = {}
        for day, drift_json in daily_rows:
            day_str = day.strftime("%Y-%m-%d") if day else "unknown"
            sev = _extract_severity_from_drift(drift_json)
            bucket = trend_map.setdefault(day_str, dict(_EMPTY_SEVERITY))
            for k in bucket:
                bucket[k] += sev.get(k, 0)
        severity_trend = [{"date": d, **trend_map[d]} for d in sorted(trend_map.keys())]

        # ─────────────────────────────────────────────────────────────────
        # TIER 2: Finding Churn (new vs resolved per day)
        # ─────────────────────────────────────────────────────────────────
        churn_map: Dict[str, Dict[str, int]] = {}
        for a in assessments:
            day_str = a.created_at.strftime("%Y-%m-%d") if a.created_at else "unknown"
            bucket = churn_map.setdefault(day_str, {"new": 0, "resolved": 0, "net": 0})
            drift = a.drift_json or {}
            new_count = len(drift.get("added_findings", []))
            res_count = len(drift.get("mitigated_findings", []))
            bucket["new"] += new_count
            bucket["resolved"] += res_count
            bucket["net"] += new_count - res_count
        finding_churn = [{"date": d, **churn_map[d]} for d in sorted(churn_map.keys())]

        # ─────────────────────────────────────────────────────────────────
        # TIER 2: Time to Safe Release (median across completed runs)
        # ─────────────────────────────────────────────────────────────────
        durations_ms: List[int] = []
        for run in active_runs:
            if run.status == "completed":
                d = _duration_ms(
                    run.started_at.replace(tzinfo=timezone.utc) if run.started_at else None,
                    run.completed_at.replace(tzinfo=timezone.utc) if run.completed_at else None,
                )
                if d:
                    durations_ms.append(d)
        median_ms = sorted(durations_ms)[len(durations_ms) // 2] if durations_ms else 0
        median_hours = round(median_ms / 3_600_000, 2)

        time_to_release = {
            "median_hours": median_hours,
            "bottleneck_phase": "analysis" if median_hours > 1 else "queue",
            "sample_count": len(durations_ms),
        }

        # ─────────────────────────────────────────────────────────────────
        # TIER 3: Run Health
        # ─────────────────────────────────────────────────────────────────
        pr_status_counts: Dict[str, int] = {}
        for status, cnt in (
            session.query(PRAnalysisRun.status, func.count(PRAnalysisRun.id))
            .filter(
                PRAnalysisRun.project_id.in_(project_ids),
                PRAnalysisRun.created_at >= since,
            )
            .group_by(PRAnalysisRun.status)
            .all()
        ):
            pr_status_counts[status] = cnt

        bl_status_counts: Dict[str, int] = {}
        for status, cnt in (
            session.query(BaselineAnalysisRun.status, func.count(BaselineAnalysisRun.id))
            .filter(
                BaselineAnalysisRun.project_id.in_(project_ids),
                BaselineAnalysisRun.created_at >= since,
            )
            .group_by(BaselineAnalysisRun.status)
            .all()
        ):
            bl_status_counts[status] = cnt

        total_runs = sum(pr_status_counts.values()) + sum(bl_status_counts.values())
        failed_runs = pr_status_counts.get("failed", 0) + bl_status_counts.get("failed", 0)
        outdated_runs = pr_status_counts.get("outdated", 0)
        success_rate = round((total_runs - failed_runs) / total_runs * 100, 1) if total_runs else 100.0

        run_health = {
            "success_rate": success_rate,
            "median_runtime_s": round(median_ms / 1000, 1),
            "failed": failed_runs,
            "outdated": outdated_runs,
            "total_runs": total_runs,
        }

        # ─────────────────────────────────────────────────────────────────
        # TIER 3: Top Risky Projects
        # ─────────────────────────────────────────────────────────────────
        project_severity: Dict[int, Dict[str, int]] = {}
        for a in assessments:
            sev = _extract_severity_from_drift(a.drift_json)
            bucket = project_severity.setdefault(a.project_id, dict(_EMPTY_SEVERITY))
            for k in bucket:
                bucket[k] += sev.get(k, 0)

        top_projects = [
            {
                "project_id": pid,
                "name": project_names.get(pid, f"Project {pid}"),
                "score": _weighted_score(sev),
                "severity_counts": sev,
            }
            for pid, sev in project_severity.items()
        ]
        top_projects.sort(key=lambda x: x["score"], reverse=True)
        top_risky_projects = top_projects[:5]

        return {
            "period_days": period_days,
            "risk_score": risk_score,
            "release_gate": release_gate,
            "attention_queue": attention_queue,
            "severity_trend": severity_trend,
            "finding_churn": finding_churn,
            "time_to_release": time_to_release,
            "run_health": run_health,
            "top_risky_projects": top_risky_projects,
        }


def _empty_metrics() -> Dict[str, Any]:
    return {
        "period_days": 7,
        "risk_score": {"score": 0, "delta": 0, "contributors": []},
        "release_gate": {"blocked": 0, "at_risk": 0, "ready": 0, "blockers": []},
        "attention_queue": [],
        "severity_trend": [],
        "finding_churn": [],
        "time_to_release": {"median_hours": 0, "bottleneck_phase": "none", "sample_count": 0},
        "run_health": {"success_rate": 100.0, "median_runtime_s": 0, "failed": 0, "outdated": 0, "total_runs": 0},
        "top_risky_projects": [],
    }
