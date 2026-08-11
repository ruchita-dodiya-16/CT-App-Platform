"""Celery periodic tasks for metrics materialization and maintenance.

Phase 3 additions:
- correlate_traces_task  — every 15 min: build prompt→PR correlation chains
- check_code_survival_task — weekly: 30/60/90-day blame-based survival checks
- send_weekly_digest_task  — weekly: build + deliver AI engineering digest
- send_monthly_report_task — monthly: build + deliver executive report
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from celery_app import celery

_logger = logging.getLogger(__name__)


@celery.task(
    name="tasks.metrics_tasks.flush_trace_buffer",
    queue="default",
    soft_time_limit=60,
    time_limit=90,
)
def flush_trace_buffer() -> dict:
    """Every 10 s: drain the Redis trace buffer into Postgres.

    Traces are written to Redis by the IDE-hook ingest path (PolicyEngine)
    for a sub-millisecond HTTP response, then persisted here in bulk.
    """
    from database.db import SessionLocal
    from services.cache.trace_buffer import drain_to_db, pending_count

    before = pending_count()
    if before == 0:
        return {"flushed": 0, "pending_before": 0}

    db = SessionLocal()
    try:
        flushed = drain_to_db(db)
        _logger.info("flush_trace_buffer: flushed=%s remaining=%s", flushed, pending_count())
        return {"flushed": flushed, "pending_before": before}
    finally:
        db.close()


@celery.task(
    name="tasks.metrics_tasks.prewarm_metrics_cache",
    queue="low_priority",
    soft_time_limit=600,
    time_limit=720,
)
def prewarm_metrics_cache() -> dict:
    """Daily: pre-compute 1d / 7d / 14d / 30d / 90d windows for all active orgs.

    Results are written to both ``metrics_snapshots`` (Postgres) and the Redis
    cache so API reads are served instantly without Postgres queries.
    """
    from database.db import SessionLocal
    from database.models.metrics_models import DevSession
    from services.cache.metrics_cache import prewarm_standard_windows

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)

        active_orgs = (
            db.query(DevSession.org_id).filter(DevSession.last_activity_at >= now - timedelta(days=7)).distinct().all()
        )

        total_written: dict = {}
        for (org_id,) in active_orgs:
            try:
                result = prewarm_standard_windows(db, org_id)
                total_written[str(org_id)] = result
            except Exception as exc:
                db.rollback()
                _logger.warning("prewarm_metrics_cache: org=%s failed: %s", org_id, exc)

        _logger.info(
            "prewarm_metrics_cache: orgs=%s windows_written=%s",
            len(active_orgs),
            sum(sum(v.values()) for v in total_written.values() if isinstance(v, dict)),
        )
        return {"orgs": len(active_orgs), "detail": total_written}
    finally:
        db.close()


@celery.task(
    name="tasks.metrics_tasks.materialize_metrics",
    queue="low_priority",
    soft_time_limit=300,
    time_limit=360,
)
def materialize_metrics() -> dict:
    """Every 15 min: compute all 14 categories for active orgs,
    write to metrics_snapshots."""
    from database.db import SessionLocal
    from database.models.metrics_models import DevSession
    from services.metrics.engineering_metrics import materialize_all

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        period_end = now
        period_start = now - timedelta(hours=24)

        active_orgs = (
            db.query(DevSession.org_id)
            .filter(DevSession.last_activity_at >= now - timedelta(hours=48))
            .distinct()
            .all()
        )

        total_snapshots = 0
        for (org_id,) in active_orgs:
            try:
                count = materialize_all(db, org_id, period_start, period_end)
                total_snapshots += count
                db.commit()
            except Exception as exc:
                db.rollback()
                _logger.warning(
                    "materialize_metrics: org=%s failed: %s",
                    org_id,
                    exc,
                )

        _logger.info(
            "materialize_metrics: orgs=%s snapshots=%s",
            len(active_orgs),
            total_snapshots,
        )
        return {"orgs": len(active_orgs), "snapshots": total_snapshots}
    finally:
        db.close()


@celery.task(
    name="tasks.metrics_tasks.run_waste_scan",
    queue="low_priority",
    soft_time_limit=120,
    time_limit=180,
)
def run_waste_scan_task() -> dict:
    """Hourly: run 8-pattern waste detection for active orgs."""
    from database.db import SessionLocal
    from database.models.metrics_models import DevSession, MetricsSnapshot
    from services.metrics.waste_detection import run_waste_scan

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        period_end = now
        period_start = now - timedelta(hours=24)

        active_orgs = (
            db.query(DevSession.org_id)
            .filter(DevSession.last_activity_at >= now - timedelta(hours=48))
            .distinct()
            .all()
        )

        total_patterns = 0
        for (org_id,) in active_orgs:
            try:
                patterns = run_waste_scan(db, org_id, period_start, period_end)
                total_patterns += len(patterns)

                if patterns:
                    snapshot = MetricsSnapshot(
                        org_id=org_id,
                        metric_category="waste_detection",
                        metric_name="waste_scan",
                        period_start=period_start,
                        period_end=period_end,
                        value_json={
                            "patterns": [p.to_dict() for p in patterns],
                            "count": len(patterns),
                        },
                    )
                    db.add(snapshot)
                    db.commit()
            except Exception as exc:
                db.rollback()
                _logger.warning(
                    "run_waste_scan: org=%s failed: %s",
                    org_id,
                    exc,
                )

        _logger.info(
            "run_waste_scan: orgs=%s patterns_found=%s",
            len(active_orgs),
            total_patterns,
        )
        return {"orgs": len(active_orgs), "patterns": total_patterns}
    finally:
        db.close()


@celery.task(
    name="tasks.metrics_tasks.infer_outcomes",
    queue="default",
    soft_time_limit=120,
    time_limit=180,
)
def infer_outcomes_task() -> dict:
    """Every 15 min: run sequence-based outcome inference
    on completed sessions."""
    from database.db import SessionLocal
    from database.models.metrics_models import DevSession
    from services.metrics.outcome_inference_sequences import (
        infer_outcomes_from_sequences,
    )

    db = SessionLocal()
    try:
        from sqlalchemy.exc import OperationalError as SAOperationalError
        from sqlalchemy.exc import ResourceClosedError as SAResourceClosedError

        now = datetime.now(timezone.utc)
        since = now - timedelta(hours=6)

        try:
            active_orgs = (
                db.query(DevSession.org_id)
                .filter(DevSession.last_activity_at >= now - timedelta(hours=48))
                .distinct()
                .all()
            )
        except (SAOperationalError, SAResourceClosedError) as exc:
            # Transient DB connection issue (stale pool connection). Log at
            # WARNING so Sentry stays quiet; the task runs every 15 min and
            # will succeed on the next cycle.
            _logger.warning("infer_outcomes: failed to query active orgs: %s", exc)
            return {"orgs": 0, "updated": 0}

        total_updated = 0
        for (org_id,) in active_orgs:
            try:
                updated = infer_outcomes_from_sequences(db, org_id, since)
                total_updated += updated
                db.commit()
            except Exception as exc:
                db.rollback()
                _logger.warning(
                    "infer_outcomes: org=%s failed: %s",
                    org_id,
                    exc,
                )

        _logger.info(
            "infer_outcomes: orgs=%s traces_updated=%s",
            len(active_orgs),
            total_updated,
        )
        return {"orgs": len(active_orgs), "updated": total_updated}
    finally:
        db.close()


@celery.task(
    name="tasks.metrics_tasks.cleanup_stale_sessions",
    queue="low_priority",
    soft_time_limit=60,
    time_limit=120,
)
def cleanup_stale_sessions() -> dict:
    """Every 30 min: mark sessions inactive for 2h as stale."""
    from database.db import SessionLocal
    from services.metrics.session_manager import mark_stale_sessions

    db = SessionLocal()
    try:
        count = mark_stale_sessions(db=db)
        db.commit()
        _logger.info("cleanup_stale_sessions: marked=%s", count)
        return {"stale_count": count}
    finally:
        db.close()


@celery.task(
    name="tasks.metrics_tasks.backfill_pr_lineage",
    queue="low_priority",
    soft_time_limit=300,
    time_limit=360,
)
def backfill_pr_lineage() -> dict:
    """Daily: scan merged PRs from last 30 days that have no lineage record,
    run 3-layer detection to backfill links."""
    from database.db import SessionLocal
    from database.models.metrics_models import PRLineage
    from services.metrics.pr_lineage_service import (
        _try_import_pr_model,
        build_lineage,
    )

    PRAnalysisRun = _try_import_pr_model()

    db = SessionLocal()
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=30)

        already_linked = db.query(PRLineage.child_pr_id).distinct().subquery()

        prs_to_check = (
            db.query(PRAnalysisRun)
            .filter(
                PRAnalysisRun.created_at >= cutoff,
                ~PRAnalysisRun.id.in_(db.query(already_linked)),
            )
            .order_by(PRAnalysisRun.created_at.desc())
            .limit(500)
            .all()
        )

        linked = 0
        for pr in prs_to_check:
            try:
                link = build_lineage(
                    db=db,
                    org_id=pr.org_id,
                    child_pr_id=pr.id,
                    pr_title=getattr(pr, "title", "") or "",
                    pr_body=getattr(pr, "body", "") or "",
                    branch_name=getattr(pr, "source_branch", "") or "",
                )
                if link:
                    linked += 1
                    db.commit()
            except Exception as exc:
                db.rollback()
                _logger.warning(
                    "backfill_pr_lineage: pr=%s failed: %s",
                    pr.id,
                    exc,
                )

        _logger.info(
            "backfill_pr_lineage: checked=%s linked=%s",
            len(prs_to_check),
            linked,
        )
        return {"checked": len(prs_to_check), "linked": linked}
    finally:
        db.close()


# ── Phase 3: Trace Correlation ────────────────────────────────────


@celery.task(
    name="tasks.metrics_tasks.correlate_traces",
    queue="low_priority",
    soft_time_limit=240,
    time_limit=300,
)
def correlate_traces_task() -> dict:
    """Every 15 min: correlate branches with traces into prompt→PR chains."""
    from database.db import SessionLocal
    from database.models.metrics_models import DevSession
    from services.metrics.trace_correlation import correlate_period

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        period_start = now - timedelta(hours=24)

        active_orgs = (
            db.query(DevSession.org_id)
            .filter(DevSession.last_activity_at >= now - timedelta(hours=48))
            .distinct()
            .all()
        )

        total_correlated = 0
        for (org_id,) in active_orgs:
            try:
                count = correlate_period(db, org_id, period_start, now)
                total_correlated += count
            except Exception as exc:
                db.rollback()
                _logger.warning("correlate_traces: org=%s failed: %s", org_id, exc)

        _logger.info(
            "correlate_traces: orgs=%d correlated=%d",
            len(active_orgs),
            total_correlated,
        )
        return {"orgs": len(active_orgs), "correlated": total_correlated}
    finally:
        db.close()


# ── Phase 3: Code Survival ────────────────────────────────────────


@celery.task(
    name="tasks.metrics_tasks.check_code_survival",
    queue="low_priority",
    soft_time_limit=600,
    time_limit=720,
)
def check_code_survival_task() -> dict:
    """Weekly: check 30/60/90-day code survival via VCS blame."""
    from database.db import SessionLocal
    from database.models.metrics_models import DevSession
    from services.metrics.code_survival import check_survival_batch

    db = SessionLocal()
    try:
        active_orgs = (
            db.query(DevSession.org_id)
            .filter(DevSession.last_activity_at >= datetime.now(timezone.utc) - timedelta(days=90))
            .distinct()
            .all()
        )

        total_updated = 0
        for (org_id,) in active_orgs:
            for age_days in (30, 60, 90):
                try:
                    updated = check_survival_batch(db, org_id, age_days=age_days)
                    total_updated += updated
                except Exception as exc:
                    db.rollback()
                    _logger.warning(
                        "check_code_survival: org=%s age=%d failed: %s",
                        org_id,
                        age_days,
                        exc,
                    )

        _logger.info(
            "check_code_survival: orgs=%d updated=%d",
            len(active_orgs),
            total_updated,
        )
        return {"orgs": len(active_orgs), "updated": total_updated}
    finally:
        db.close()


# ── Phase 3: Auto Reports ─────────────────────────────────────────


@celery.task(
    name="tasks.metrics_tasks.send_weekly_digest",
    queue="low_priority",
    soft_time_limit=300,
    time_limit=360,
)
def send_weekly_digest_task() -> dict:
    """Weekly: build and deliver AI engineering digest to Slack + email."""
    import os

    from database.db import SessionLocal
    from database.models.metrics_models import DevSession
    from reporting.ai_engineering_digest import build_weekly_digest, deliver_digest

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        active_orgs = (
            db.query(DevSession.org_id).filter(DevSession.last_activity_at >= now - timedelta(days=14)).distinct().all()
        )

        sent = 0
        for (org_id,) in active_orgs:
            try:
                bundle = build_weekly_digest(db, org_id, period_end=now)
                slack_url = os.getenv("SLACK_DIGEST_WEBHOOK_URL")
                email_recipients_raw = os.getenv("DIGEST_EMAIL_RECIPIENTS", "")
                email_recipients = [e.strip() for e in email_recipients_raw.split(",") if e.strip()]
                if slack_url or email_recipients:
                    deliver_digest(
                        bundle,
                        slack_webhook_url=slack_url,
                        email_recipients=email_recipients or None,
                    )
                sent += 1
            except Exception as exc:
                db.rollback()
                _logger.warning("send_weekly_digest: org=%s failed: %s", org_id, exc)

        _logger.info("send_weekly_digest: orgs=%d sent=%d", len(active_orgs), sent)
        return {"orgs": len(active_orgs), "sent": sent}
    finally:
        db.close()


@celery.task(
    name="tasks.metrics_tasks.send_monthly_report",
    queue="low_priority",
    soft_time_limit=600,
    time_limit=720,
)
def send_monthly_report_task() -> dict:
    """Monthly: build and deliver executive engineering report."""
    import os

    from database.db import SessionLocal
    from database.models.metrics_models import DevSession
    from reporting.ai_engineering_digest import build_monthly_report, deliver_digest

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        active_orgs = (
            db.query(DevSession.org_id).filter(DevSession.last_activity_at >= now - timedelta(days=60)).distinct().all()
        )

        sent = 0
        for (org_id,) in active_orgs:
            try:
                bundle = build_monthly_report(db, org_id, period_end=now)
                slack_url = os.getenv("SLACK_DIGEST_WEBHOOK_URL")
                email_recipients_raw = os.getenv("DIGEST_EMAIL_RECIPIENTS", "")
                email_recipients = [e.strip() for e in email_recipients_raw.split(",") if e.strip()]
                if slack_url or email_recipients:
                    deliver_digest(
                        bundle,
                        slack_webhook_url=slack_url,
                        email_recipients=email_recipients or None,
                    )
                sent += 1
            except Exception as exc:
                db.rollback()
                _logger.warning("send_monthly_report: org=%s failed: %s", org_id, exc)

        _logger.info("send_monthly_report: orgs=%d sent=%d", len(active_orgs), sent)
        return {"orgs": len(active_orgs), "sent": sent}
    finally:
        db.close()
