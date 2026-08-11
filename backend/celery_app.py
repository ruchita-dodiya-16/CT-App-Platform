"""
Celery application configuration.

Broker: RabbitMQ  |  Result backend: Redis
Queues: high_priority, default, low_priority, webhooks, analysis
"""

import datetime
import logging
import os

import pytz
from celery import Celery, signals
from celery.schedules import crontab
from celery.worker.control import control_command
from dotenv import load_dotenv
from kombu import Exchange, Queue

load_dotenv()

# Register ai_runtime tools (project-analysis MCP, filesystem, subagents) before workers run tasks.
import ai_runtime.tools  # noqa: F401

logger = logging.getLogger(__name__)


def _digest_nowfun() -> datetime.datetime:
    """Return current datetime in the configured digest timezone.

    Must be a named module-level function (not a lambda) so that Celery Beat's
    PersistentScheduler can pickle the crontab entry into celerybeat-schedule.
    """
    tz = pytz.timezone(os.getenv("DAILY_DIGEST_TZ", "UTC"))
    return datetime.datetime.now(tz)


RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://ct_user:ct_pass@localhost:5672/ct_vhost")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
RABBITMQ_CONSUMER_TIMEOUT_MS = int(os.getenv("RABBITMQ_CONSUMER_TIMEOUT_MS", "3600000"))
RABBITMQ_HEARTBEAT_SEC = int(os.getenv("RABBITMQ_HEARTBEAT_SEC", "300"))

celery = Celery(
    "ct_tasks",
    broker=RABBITMQ_URL,
    backend=REDIS_URL,
    include=[
        "tasks.brain_bridge_tasks",
        "tasks.notification_tasks",
        "tasks.webhook_tasks",
        "tasks.integration_tasks",
        "tasks.governance_tasks",
        "tasks.agent_tasks",
        "tasks.prs_tasks",
        "tasks.pr_analysis_tasks",
        "tasks.document_tasks",
        "tasks.docs_backfill_tasks",
        "tasks.ticket_backfill_tasks",
        "tasks.reporting_tasks",
        "tasks.autofix_tasks",
        "tasks.metrics_intelligence_tasks",
        "tasks.metrics_tasks",
    ],
)

celery.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    result_expires=86400 * 7,
    result_extended=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_time_limit=600,
    task_soft_time_limit=540,
    worker_prefetch_multiplier=4,
    worker_concurrency=4,
    task_queues=(
        Queue("high_priority", Exchange("high_priority"), routing_key="high"),
        Queue("default", Exchange("default"), routing_key="default"),
        Queue("low_priority", Exchange("low_priority"), routing_key="low"),
        Queue("webhooks", Exchange("webhooks"), routing_key="webhooks"),
        Queue("analysis", Exchange("analysis"), routing_key="analysis"),
        Queue("brain_bridge", Exchange("brain_bridge"), routing_key="brain_bridge"),
    ),
    task_default_queue="default",
    task_default_exchange="default",
    task_default_routing_key="default",
    task_routes={
        "tasks.governance_tasks.*": {"queue": "high_priority"},
        "tasks.brain_bridge_tasks.*": {"queue": "brain_bridge"},
        "tasks.docs_backfill_tasks.*": {"queue": "brain_bridge"},
        "tasks.github_backfill_tasks.*": {"queue": "brain_bridge"},
        "tasks.ticket_backfill_tasks.*": {"queue": "brain_bridge"},
        "tasks.webhook_tasks.*": {"queue": "webhooks"},
        "tasks.notification_tasks.*": {"queue": "low_priority"},
        "tasks.integration_tasks.*": {"queue": "default"},
        "tasks.agent_tasks.*": {"queue": "default"},
        "tasks.prs_tasks.*": {"queue": "analysis"},
        "tasks.pr_analysis_tasks.*": {"queue": "analysis"},
        "tasks.document_tasks.*": {"queue": "analysis"},
        "tasks.autofix_tasks.*": {"queue": "analysis"},
        "tasks.metrics_intelligence_tasks.*": {"queue": "low_priority"},
        "tasks.metrics_tasks.*": {"queue": "low_priority"},
    },
    beat_schedule={
        "flush-governance-traces": {
            "task": "tasks.governance_tasks.flush_trace_buffer",
            "schedule": 5.0,
            "kwargs": {"batch_size": 200},
        },
        "cleanup-expired-ide-tokens": {
            "task": "tasks.integration_tasks.cleanup_expired_ide_tokens",
            "schedule": 300.0,
        },
        "sync-integrations": {
            "task": "tasks.integration_tasks.sync_all_integrations",
            "schedule": 3600.0,
        },
        "dispatch-brain-outbox": {
            "task": "tasks.brain_bridge_tasks.schedule_brain_outbox_dispatch",
            "schedule": 30.0,
        },
        "cleanup-brain-outbox": {
            "task": "tasks.brain_bridge_tasks.cleanup_brain_outbox_retention",
            "schedule": 86400.0,
        },
        "backfill-brain-tickets": {
            "task": "tasks.ticket_backfill_tasks.schedule_ticket_backfill",
            "schedule": 3600.0,
        },
        "backfill-brain-docs": {
            "task": "tasks.docs_backfill_tasks.schedule_docs_backfill",
            "schedule": 3600.0,
        },
        # ── Phase H / §4.4: nightly ExpertiseAtom materialiser ──────
        # Walks PersonAtom + DecisionAtom + DiscussionAtom + RfcAtom +
        # MeetingDecisionAtom density per org and emits one
        # ExpertiseAtom per (person, domain) pair to ``atoms.expertise``.
        # Runs at 02:00 UTC to avoid contention with the daily digest.
        "materialize-expertise-atoms": {
            "task": "tasks.brain_bridge_tasks.materialize_expertise_atoms",
            "schedule": crontab(hour=2, minute=0),
        },
        "daily-digest": {
            "task": "tasks.reporting_tasks.daily_digest",
            "schedule": crontab(
                hour=8,
                minute=0,
                nowfun=_digest_nowfun,
            ),
        },
        "cleanup-merge-queue": {
            "task": "tasks.autofix_tasks.cleanup_merge_queue",
            "schedule": 900.0,
        },
        "materialize-metrics": {
            "task": "tasks.metrics_tasks.materialize_metrics",
            "schedule": 900.0,
        },
        "run-waste-scan": {
            "task": "tasks.metrics_tasks.run_waste_scan",
            "schedule": 3600.0,
        },
        "infer-outcomes": {
            "task": "tasks.metrics_tasks.infer_outcomes",
            "schedule": 900.0,
        },
        "cleanup-stale-sessions": {
            "task": "tasks.metrics_tasks.cleanup_stale_sessions",
            "schedule": 1800.0,
        },
        "backfill-pr-lineage": {
            "task": "tasks.metrics_tasks.backfill_pr_lineage",
            "schedule": crontab(hour=3, minute=0),
        },
        # ── Phase 3: Trace correlation ──────────────────────────────────────
        # Every 15 min alongside materialization: build prompt→PR chains.
        "correlate-traces": {
            "task": "tasks.metrics_tasks.correlate_traces",
            "schedule": 900.0,
        },
        # ── Phase 3: Code survival checks ──────────────────────────────────
        # Weekly on Sunday at 04:00 UTC: 30/60/90-day blame checks.
        "check-code-survival": {
            "task": "tasks.metrics_tasks.check_code_survival",
            "schedule": crontab(day_of_week=0, hour=4, minute=0),
        },
        # ── Phase 3: Weekly digest ──────────────────────────────────────────
        # Monday at 08:00 UTC: build + deliver weekly AI engineering digest.
        "send-weekly-digest": {
            "task": "tasks.metrics_tasks.send_weekly_digest",
            "schedule": crontab(day_of_week=1, hour=8, minute=0),
        },
        # ── Phase 3: Monthly executive report ──────────────────────────────
        # 1st of each month at 07:00 UTC.
        "send-monthly-report": {
            "task": "tasks.metrics_tasks.send_monthly_report",
            "schedule": crontab(day_of_month=1, hour=7, minute=0),
        },
        # ── Metrics trace buffer + cache ────────────────────────────────────
        # Drain the Redis metrics trace buffer into Postgres every 10 s.
        # Traces are pushed to Redis by PolicyEngine for a sub-ms response;
        # this task handles the actual DB persistence asynchronously.
        "flush-metrics-trace-buffer": {
            "task": "tasks.metrics_tasks.flush_trace_buffer",
            "schedule": 10.0,
        },
        # Daily at 01:00 UTC: pre-compute 1d / 7d / 14d / 30d / 90d metric
        # windows for all active orgs and warm the Redis cache so dashboards
        # load instantly throughout the day without Postgres queries.
        "prewarm-metrics-cache": {
            "task": "tasks.metrics_tasks.prewarm_metrics_cache",
            "schedule": crontab(hour=1, minute=0),
        },
    },
    broker_connection_retry_on_startup=True,
    broker_connection_max_retries=10,
    broker_transport_options={
        "confirm_publish": True,
        "consumer_timeout": RABBITMQ_CONSUMER_TIMEOUT_MS,
    },
    broker_heartbeat=RABBITMQ_HEARTBEAT_SEC,
    broker_heartbeat_checkrate=2,
    task_track_started=True,
    task_send_sent_event=True,
)

from observability.celery_integration import setup_celery_observability

setup_celery_observability(celery)


# ── Plugin registry bootstrap ─────────────────────────────────────────────────
# PluginRegistry._plugins is an in-process class-level dict that starts empty
# in every process. The FastAPI process populates it in its lifespan hook.
#
# For Celery we use `worker_process_init` (not `worker_init` and not
# module-level code) because:
#
#   - `worker_init` fires in the *parent* process before the prefork pool is
#     created. Children inherit a copy of the dict via fork, but any worker
#     process spawned *later* by the autoscaler starts fresh — it misses the
#     registry entirely.
#
#   - Module-level code runs when celery_app is *imported*, which can happen
#     in the parent before forking. Same autoscaler blind spot as above, and
#     it also runs unnecessarily in non-worker contexts (beat, shell, tests).
#
#   - `worker_process_init` fires inside *each* forked child process,
#     immediately after the fork, before the worker starts consuming tasks.
#     This guarantees every pool worker — whether spawned at startup or
#     dynamically by the autoscaler — has a fully populated registry before
#     it processes its first task.
#
# The signal is also safe for solo/gevent/eventlet concurrency models because
# those models still emit `worker_process_init` (they just don't fork).
@signals.worker_ready.connect
def _cleanup_stale_analysis_runs(**kwargs):
    """Mark any IN_PROGRESS baseline/PR analysis runs as FAILED on worker startup.

    If the worker was killed mid-analysis (OOM, restart, hard time-limit kill),
    those runs stay IN_PROGRESS in the DB forever and the UI shows them stuck.
    Runs that are genuinely in-progress cannot exist at startup because this
    worker process has just started and hasn't picked up any tasks yet.
    """
    try:
        from datetime import datetime as _dt
        from datetime import timezone as _tz

        from database.db import get_db_session
        from database.models.baseline_run_models import BaselineAnalysisRun, BaselineRunStatus

        with get_db_session() as session:
            stale = (
                session.query(BaselineAnalysisRun)
                .filter(BaselineAnalysisRun.status == BaselineRunStatus.IN_PROGRESS.value)
                .all()
            )
            for run in stale:
                run.status = BaselineRunStatus.FAILED.value
                run.completed_at = _dt.now(_tz.utc)
                run.error_message = "Worker restarted while analysis was in progress"
            if stale:
                session.flush()
                logger.info(
                    "Cleaned up %d stale IN_PROGRESS baseline runs on worker startup",
                    len(stale),
                )
    except Exception as exc:
        logger.warning("Could not clean up stale baseline runs on startup: %s", exc)

    try:
        from datetime import datetime as _dt
        from datetime import timezone as _tz

        from database.db import get_db_session
        from database.models.pr_analysis_models import PRAnalysisRun, PRAnalysisRunStatus

        with get_db_session() as session:
            stale_pr = (
                session.query(PRAnalysisRun).filter(PRAnalysisRun.status == PRAnalysisRunStatus.IN_PROGRESS.value).all()
            )
            for run in stale_pr:
                run.status = PRAnalysisRunStatus.FAILED.value
                run.error_message = "Worker restarted while PR analysis was in progress"
            if stale_pr:
                session.flush()
                logger.info(
                    "Cleaned up %d stale IN_PROGRESS PR analysis runs on worker startup",
                    len(stale_pr),
                )
    except Exception as exc:
        logger.warning("Could not clean up stale PR analysis runs on startup: %s", exc)


@signals.worker_process_init.connect
def _bootstrap_plugin_registry(**kwargs):
    from ai_runtime.config import validate_at_startup
    from ai_runtime.telemetry import setup_langsmith
    from plugins.registry import PluginRegistry

    # Configure LangSmith tracing in every worker process so token/cost data
    # is visible in the LangSmith UI. setup_langsmith() is safe to call even
    # when LANGSMITH_TRACING is false — it returns False silently.
    setup_langsmith()

    # Validate LLM profiles so misconfigured workers surface errors at startup, not at task time.
    try:
        validate_at_startup()
        logger.info("LLM profile configuration validated in worker process (pid=%s)", os.getpid())
    except Exception as exc:  # noqa: BLE001
        logger.warning("LLM profile validation warning in worker (pid=%s): %s", os.getpid(), exc)

    PluginRegistry.discover_and_register()
    logger.info(
        "Plugin registry bootstrapped in worker process (pid=%s): %s",
        os.getpid(),
        [p.plugin_id for p in PluginRegistry.list_all()],
    )


# ── Plugin registry control command ──────────────────────────────────────────
# Registers `reload_plugin_registry` as a Celery remote-control command.
# Control commands travel over the control/reply fanout exchange — no task
# queue, no result backend, no worker slots consumed.
#
# Usage (CLI):
#   celery -A celery_app control reload_plugin_registry
#
# Usage (manage.py):
#   python manage.py plugins refresh
#   python manage.py plugins refresh --timeout 30
#
# The handler runs synchronously inside the control consumer of each worker
# process that receives the broadcast. `state` is the ControlDispatch state
# object provided by Celery — always accept **kwargs to stay forward-compatible.
@control_command(
    name="reload_plugin_registry",
    signature="[worker1 [worker2 [...]]]",
)
def reload_plugin_registry(state, **kwargs):
    """Re-discover and register all plugins in this worker process."""
    from plugins.registry import PluginRegistry

    before = {p.plugin_id for p in PluginRegistry.list_all()}
    PluginRegistry.clear()
    PluginRegistry.discover_and_register()
    after = {p.plugin_id for p in PluginRegistry.list_all()}

    added = sorted(after - before)
    removed = sorted(before - after)

    logger.info(
        "Plugin registry reloaded via control command (pid=%s): %s  added=%s removed=%s",
        os.getpid(),
        sorted(after),
        added,
        removed,
    )
    return {
        "ok": True,
        "pid": os.getpid(),
        "plugins": sorted(after),
        "added": added,
        "removed": removed,
    }
