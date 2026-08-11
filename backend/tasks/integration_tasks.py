"""
Integration maintenance tasks — cleanup, periodic sync.
"""

import logging
from datetime import datetime, timedelta, timezone

from celery_app import celery
from database.db import get_db_session
from database.models.ide_models import IdeSession, IdeSetupToken

logger = logging.getLogger(__name__)


@celery.task(name="tasks.integration_tasks.cleanup_expired_ide_tokens")
def cleanup_expired_ide_tokens():
    """Remove expired IDE setup tokens and mark stale sessions as inactive."""
    from sqlalchemy import func as sa_func
    from sqlalchemy.exc import OperationalError

    now = datetime.now(timezone.utc)
    stale_threshold = now - timedelta(minutes=10)

    deleted = 0
    stale: list = []

    try:
        with get_db_session() as session:
            deleted = (
                session.query(IdeSetupToken).filter(IdeSetupToken.expires_at < now).delete(synchronize_session=False)
            )
            # Flush the delete so the connection is in a clean state before the
            # subsequent SELECT. Without this, psycopg pool ping can fail to
            # toggle autocommit on a connection that is mid-transaction
            # (CT-DEV-81 / CT-DEV-7X).
            session.flush()

            active_ts = sa_func.coalesce(
                IdeSession.last_active_at,
                IdeSession.last_heartbeat,
            )
            stale = (
                session.query(IdeSession)
                .filter(
                    IdeSession.status == "active",
                    active_ts < stale_threshold,
                )
                .all()
            )
            for s in stale:
                s.status = "inactive"
    except OperationalError as exc:
        # Transient DB connection drop (server closed connection mid-operation).
        # The task runs on a beat schedule and will succeed on the next cycle.
        # ProgrammingError (wrong SQL) is intentionally NOT caught here — that
        # is a real code bug that should surface as an exception in Sentry.
        logger.warning(
            "cleanup_expired_ide_tokens: DB connection error (will retry next cycle): %s",
            exc,
        )
        return {"tokens_deleted": deleted, "sessions_marked_inactive": 0, "error": "db_connection"}

    logger.info(
        "Cleaned %d expired tokens, marked %d stale sessions",
        deleted,
        len(stale),
    )
    return {
        "tokens_deleted": deleted,
        "sessions_marked_inactive": len(stale),
    }


@celery.task(name="tasks.integration_tasks.sync_all_integrations")
def sync_all_integrations():
    """Periodic sync for connected integrations (placeholder)."""
    logger.info("Running integration sync cycle")
    return {"ok": True, "message": "sync complete (no-op placeholder)"}
