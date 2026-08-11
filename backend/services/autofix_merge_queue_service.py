"""Deferred merge queue — enqueue, retry, expire, and cleanup helpers.

When a squash-merge attempt is blocked by GitHub branch protection
(e.g. required reviews, required CI), the PR is enqueued here.
Webhook events (check_suite.completed, pull_request_review.submitted, etc.)
trigger re-evaluation; a Celery beat task expires stale entries.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from database.db import get_db_session
from database.models.autofix_run_models import (
    AutoFixMergeQueue,
    MergeQueueStatus,
)

logger = logging.getLogger(__name__)

_DEFAULT_QUEUE_TTL_HOURS = 24


def enqueue(
    *,
    project_id: int,
    run_id: str,
    repo_full_name: str,
    pr_number: int,
    finding_id: str,
    merge_method: str = "squash",
    commit_title: str = "",
    last_error: str = "",
    ttl_hours: int = _DEFAULT_QUEUE_TTL_HOURS,
) -> int | None:
    """Insert or update a merge queue entry. Returns the row id or None on error."""
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=ttl_hours)
    try:
        with get_db_session() as db:
            existing = (
                db.query(AutoFixMergeQueue)
                .filter(
                    AutoFixMergeQueue.repo_full_name == repo_full_name,
                    AutoFixMergeQueue.pr_number == pr_number,
                )
                .first()
            )
            if existing:
                existing.status = MergeQueueStatus.PENDING.value
                existing.last_attempt_at = now
                existing.attempt_count = (existing.attempt_count or 0) + 1
                existing.last_error = last_error[:4000] if last_error else None
                existing.expires_at = expires
                existing.run_id = run_id
                existing.finding_id = finding_id
                db.flush()
                return existing.id

            row = AutoFixMergeQueue(
                project_id=project_id,
                run_id=run_id,
                repo_full_name=repo_full_name,
                pr_number=pr_number,
                finding_id=finding_id,
                merge_method=merge_method,
                commit_title=commit_title or None,
                status=MergeQueueStatus.PENDING.value,
                last_attempt_at=now,
                attempt_count=1,
                last_error=last_error[:4000] if last_error else None,
                expires_at=expires,
            )
            db.add(row)
            db.flush()
            return row.id
    except Exception as exc:
        logger.warning("merge_queue enqueue failed: %s", exc)
        return None


def pending_for_repo_pr(repo_full_name: str, pr_number: int) -> AutoFixMergeQueue | None:
    """Return the pending queue entry for a specific PR, or None."""
    try:
        with get_db_session() as db:
            return (
                db.query(AutoFixMergeQueue)
                .filter(
                    AutoFixMergeQueue.repo_full_name == repo_full_name,
                    AutoFixMergeQueue.pr_number == pr_number,
                    AutoFixMergeQueue.status == MergeQueueStatus.PENDING.value,
                )
                .first()
            )
    except Exception as exc:
        logger.debug("pending_for_repo_pr skip: %s", exc)
        return None


def pending_prs_for_repo(repo_full_name: str) -> list[dict[str, Any]]:
    """All pending queue entries for a repo (used when check_suite fires on a branch)."""
    try:
        with get_db_session() as db:
            rows = (
                db.query(AutoFixMergeQueue)
                .filter(
                    AutoFixMergeQueue.repo_full_name == repo_full_name,
                    AutoFixMergeQueue.status == MergeQueueStatus.PENDING.value,
                )
                .all()
            )
            return [
                {
                    "id": r.id,
                    "project_id": r.project_id,
                    "run_id": r.run_id,
                    "repo_full_name": r.repo_full_name,
                    "pr_number": r.pr_number,
                    "finding_id": r.finding_id,
                    "merge_method": r.merge_method,
                    "commit_title": r.commit_title,
                    "attempt_count": r.attempt_count,
                    "expires_at": r.expires_at.isoformat() if r.expires_at else None,
                }
                for r in rows
            ]
    except Exception as exc:
        logger.debug("pending_prs_for_repo skip: %s", exc)
        return []


def mark_merged(row_id: int, merge_sha: str) -> None:
    try:
        with get_db_session() as db:
            row = db.query(AutoFixMergeQueue).filter(AutoFixMergeQueue.id == row_id).first()
            if row:
                row.status = MergeQueueStatus.MERGED.value
                row.merge_sha = merge_sha
                row.last_attempt_at = datetime.now(timezone.utc)
    except Exception as exc:
        logger.debug("mark_merged skip: %s", exc)


def mark_failed(row_id: int, error: str) -> None:
    try:
        with get_db_session() as db:
            row = db.query(AutoFixMergeQueue).filter(AutoFixMergeQueue.id == row_id).first()
            if row:
                row.status = MergeQueueStatus.FAILED.value
                row.last_error = error[:4000]
                row.last_attempt_at = datetime.now(timezone.utc)
    except Exception as exc:
        logger.debug("mark_failed skip: %s", exc)


def bump_attempt(row_id: int, error: str) -> None:
    """Record a failed re-attempt without removing from queue."""
    try:
        with get_db_session() as db:
            row = db.query(AutoFixMergeQueue).filter(AutoFixMergeQueue.id == row_id).first()
            if row:
                row.attempt_count = (row.attempt_count or 0) + 1
                row.last_attempt_at = datetime.now(timezone.utc)
                row.last_error = error[:4000]
    except Exception as exc:
        logger.debug("bump_attempt skip: %s", exc)


def expire_stale(max_age_hours: int = _DEFAULT_QUEUE_TTL_HOURS) -> int:
    """Mark all pending entries older than their expires_at as expired. Returns count."""
    now = datetime.now(timezone.utc)
    count = 0
    try:
        with get_db_session() as db:
            rows = (
                db.query(AutoFixMergeQueue)
                .filter(
                    AutoFixMergeQueue.status == MergeQueueStatus.PENDING.value,
                    AutoFixMergeQueue.expires_at < now,
                )
                .all()
            )
            for row in rows:
                row.status = MergeQueueStatus.EXPIRED.value
                row.last_error = "TTL expired"
                count += 1
    except Exception as exc:
        logger.debug("expire_stale skip: %s", exc)
    return count


def pending_count() -> int:
    try:
        with get_db_session() as db:
            return (
                db.query(AutoFixMergeQueue).filter(AutoFixMergeQueue.status == MergeQueueStatus.PENDING.value).count()
            )
    except Exception:
        return 0
