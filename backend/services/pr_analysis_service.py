"""
PR Analysis Service — lifecycle management for per-PR analysis runs.

Responsibilities:
- Upsert ``PRAnalysisRun`` tracking rows (one per project+PR).
- Drive status transitions through the full state machine.
- Revoke in-flight Celery tasks on new commits (revoke_and_restart).
- Clean up partial disk artifacts after revocation.
- Validate whether a new trigger is allowed (can_trigger).
- Dispatch fresh PR analysis after revocation or on initial trigger.

All public methods use ``get_db_session()`` and are safe to call from
Celery workers, FastAPI routes, and webhook handlers.
"""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.redis_pool import get_redis
from database.db import get_db_session
from database.models.pr_analysis_models import (
    ACTIVE_STATUSES,
    TERMINAL_ANALYZED_STATUSES,
    PRAnalysisRun,
    PRAnalysisRunStatus,
)

logger = logging.getLogger(__name__)

# Redis lock key template — must match pr_analysis_tasks.py
_LOCK_KEY_TEMPLATE = "pr_analysis:{org_id}:{repo_full_name}:{pr_number}"
_BASELINE_LOCK_KEY_TEMPLATE = "baseline_analysis:{project_id}"
_ACTIVE_RECONCILE_TIMEOUT = timedelta(minutes=50)
_TERMINAL_TASK_STATES = {"SUCCESS", "FAILURE", "REVOKED"}


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _resolve_org_id(project_id: int, session: Session) -> Optional[int]:
    """Look up org_id for a project (needed for Redis lock key)."""
    from database.models.project_models import Project

    row = session.execute(select(Project.org_id).where(Project.id == project_id)).first()
    return row[0] if row else None


def _build_pr_lock_key(org_id: int, repo_full_name: str, pr_number: int) -> str:
    return _LOCK_KEY_TEMPLATE.format(
        org_id=org_id,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
    )


def _build_baseline_lock_key(project_id: int) -> str:
    return _BASELINE_LOCK_KEY_TEMPLATE.format(project_id=project_id)


def _force_release_redis_lock(key: str) -> None:
    """Force-delete a Redis lock key (used after revoking a task)."""
    try:
        r = get_redis()
        r.delete(key)
        logger.debug("Force-released Redis lock: %s", key)
    except Exception as exc:
        logger.warning("Failed to release Redis lock %s: %s", key, exc)


def _revoke_celery_task(task_id: Optional[str], label: str = "task") -> None:
    """Send SIGTERM to a Celery worker via control.revoke."""
    if not task_id:
        return
    try:
        from celery_app import celery

        celery.control.revoke(task_id, terminate=True, signal="SIGTERM")
        logger.info("Revoked Celery %s %s", label, task_id)
    except Exception as exc:
        logger.warning(
            "Could not revoke Celery %s %s (worker may be unreachable): %s",
            label,
            task_id,
            exc,
        )


def _celery_task_state(task_id: Optional[str]) -> Optional[str]:
    """Best-effort Celery task state lookup for reconciliation."""
    if not task_id:
        return None
    try:
        from celery_app import celery

        return str(celery.AsyncResult(task_id).state or "").upper() or None
    except Exception as exc:
        logger.debug("Could not read Celery state for %s: %s", task_id, exc)
        return None


def _celery_task_result(task_id: Optional[str]) -> Any:
    """Best-effort Celery task result lookup for reconciliation."""
    if not task_id:
        return None
    try:
        from celery_app import celery

        return celery.AsyncResult(task_id).result
    except Exception as exc:
        logger.debug("Could not read Celery result for %s: %s", task_id, exc)
        return None


def _active_run_reference_time(run: PRAnalysisRun) -> datetime:
    return run.started_at or run.updated_at or run.created_at or _now()


def _normalize_repo(repo_full_name: Optional[str]) -> str:
    return (repo_full_name or "").strip()


def pr_analysis_artifact_exists(project_id: int, pr_number: int) -> bool:
    """True when the PR-specific threat model JSON exists on disk."""
    try:
        from project_analysis.workspace import analysis_root

        path = analysis_root(project_id) / f"pr_analysis_threat_model_{pr_number}.json"
        return path.is_file()
    except Exception as exc:
        logger.debug("pr_analysis_artifact_exists check failed: %s", exc)
        return False


def _run_has_valid_completion(run: PRAnalysisRun) -> bool:
    """True when the run has a persisted assessment or on-disk PR artifact."""
    if run.assessment_id:
        return True
    return pr_analysis_artifact_exists(run.project_id, run.pr_number)


def derive_analysis_quality(
    run: PRAnalysisRun,
    *,
    artifact_present: bool,
) -> str:
    """Return analysis_quality: full | degraded | failed."""
    status = run.status
    if status == PRAnalysisRunStatus.FAILED.value:
        return "failed"
    if (
        status
        in (
            PRAnalysisRunStatus.COMPLETED_WITH_WARNINGS.value,
            PRAnalysisRunStatus.COMPLETED.value,
        )
        and not artifact_present
    ):
        return "degraded"
    if status == PRAnalysisRunStatus.COMPLETED_WITH_WARNINGS.value:
        return "degraded"
    if status == PRAnalysisRunStatus.COMPLETED.value and artifact_present:
        return "full"
    if status in (s.value for s in TERMINAL_ANALYZED_STATUSES) and artifact_present:
        return "full"
    return "degraded" if status in (s.value for s in TERMINAL_ANALYZED_STATUSES) else "failed"


def latest_run_sequence_subquery(project_id: int):
    """Subquery: max run_sequence per (project_id, repo_full_name, pr_number)."""
    from sqlalchemy import func

    return (
        select(
            PRAnalysisRun.project_id,
            PRAnalysisRun.repo_full_name,
            PRAnalysisRun.pr_number,
            func.max(PRAnalysisRun.run_sequence).label("max_seq"),
        )
        .where(PRAnalysisRun.project_id == project_id)
        .group_by(
            PRAnalysisRun.project_id,
            PRAnalysisRun.repo_full_name,
            PRAnalysisRun.pr_number,
        )
        .subquery()
    )


def _apply_repo_pr_filter(q, project_id: int, pr_number: int, repo_full_name: Optional[str]):
    """Scope a PRAnalysisRun query to project + PR (+ repo when provided)."""
    q = q.filter(
        PRAnalysisRun.project_id == project_id,
        PRAnalysisRun.pr_number == pr_number,
    )
    repo = _normalize_repo(repo_full_name)
    if repo:
        q = q.filter(PRAnalysisRun.repo_full_name == repo)
    return q


def _is_active_run_stale(run: PRAnalysisRun, *, now: datetime) -> bool:
    ref = _active_run_reference_time(run)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    return now - ref > _ACTIVE_RECONCILE_TIMEOUT


def _get_active_baseline_run(project_id: int, session: Session):
    """Return the active BaselineAnalysisRun for *project_id*, or None.

    **Single source of truth** for "is a baseline already in flight?".
    All dedup checks must go through this function so that the answer is
    always derived from the same table with the same status filter.
    """
    from database.models.baseline_run_models import BaselineAnalysisRun, BaselineRunStatus

    return (
        session.query(BaselineAnalysisRun)
        .filter(
            BaselineAnalysisRun.project_id == project_id,
            BaselineAnalysisRun.status.in_([BaselineRunStatus.PENDING.value, BaselineRunStatus.IN_PROGRESS.value]),
        )
        .first()
    )


def _cancel_pending_baseline_run(project_id: int, job_id: str) -> None:
    """Best-effort: mark a PENDING BaselineAnalysisRun row as FAILED.

    Called when Celery dispatch fails after the row was already created so we
    don't leave a ghost PENDING entry that blocks future runs.
    """
    from database.models.baseline_run_models import (
        BaselineAnalysisRun,
        BaselineRunStatus,
    )

    try:
        with get_db_session() as session:
            run = (
                session.query(BaselineAnalysisRun)
                .filter(
                    BaselineAnalysisRun.project_id == project_id,
                    BaselineAnalysisRun.job_id == job_id,
                    BaselineAnalysisRun.status == BaselineRunStatus.PENDING.value,
                )
                .first()
            )
            if run:
                run.status = BaselineRunStatus.FAILED.value
                run.error_message = "Celery dispatch failed before task started"
    except Exception as exc:
        logger.warning("_cancel_pending_baseline_run: %s", exc)


# ─────────────────────────────────────────────────────────────────────────────
# Artifact cleanup
# ─────────────────────────────────────────────────────────────────────────────


def cleanup_partial_artifacts(project_id: int, pr_number: int) -> None:
    """Remove disk artifacts left by a revoked PR analysis run.

    Deletes the pr-specific scratch directory inside the project workspace
    (if it exists).  Errors are logged but never raised — cleanup must not
    block the restart flow.
    """
    try:
        from project_analysis.workspace import analysis_root

        root = analysis_root(project_id)
        pr_scratch = root / f"pr_{pr_number}"
        if pr_scratch.is_dir():
            shutil.rmtree(pr_scratch, ignore_errors=True)
            logger.info(
                "Cleaned up partial PR artifacts for project=%s pr=#%s at %s",
                project_id,
                pr_number,
                pr_scratch,
            )
        # Also remove any temp files matching pr_<number>_* in analysis root
        for tmp in root.glob(f"pr_{pr_number}_*"):
            try:
                if tmp.is_file():
                    tmp.unlink()
                elif tmp.is_dir():
                    shutil.rmtree(tmp, ignore_errors=True)
            except OSError:
                pass
    except Exception as exc:
        logger.warning(
            "cleanup_partial_artifacts failed for project=%s pr=#%s: %s",
            project_id,
            pr_number,
            exc,
        )


# ─────────────────────────────────────────────────────────────────────────────
# Core CRUD / status transitions
# ─────────────────────────────────────────────────────────────────────────────


class PRAnalysisService:
    """Stateless service — all methods are @staticmethod."""

    # ── Upsert / lookup ──────────────────────────────────────────────────────

    @staticmethod
    def get_or_create_run(
        project_id: int,
        pr_number: int,
        *,
        pr_url: str = "",
        pr_title: Optional[str] = None,
        pr_author: Optional[str] = None,
        repo_full_name: str = "",
        base_branch: Optional[str] = None,
        latest_head_sha: Optional[str] = None,
    ) -> PRAnalysisRun:
        """Return existing run or create a new NOT_RUN row.

        Only creates; never overwrites status or task IDs on existing rows
        (use the dedicated transition methods for that).
        """
        with get_db_session() as session:
            q = session.query(PRAnalysisRun)
            run = (
                _apply_repo_pr_filter(q, project_id, pr_number, repo_full_name)
                .order_by(PRAnalysisRun.run_sequence.desc())
                .with_for_update()
                .first()
            )
            if run is None:
                run = PRAnalysisRun(
                    project_id=project_id,
                    pr_number=pr_number,
                    pr_url=pr_url,
                    pr_title=pr_title,
                    pr_author=pr_author,
                    repo_full_name=repo_full_name,
                    base_branch=base_branch,
                    latest_head_sha=latest_head_sha,
                    status=PRAnalysisRunStatus.NOT_RUN.value,
                )
                session.add(run)
                session.flush()
                logger.info(
                    "Created PRAnalysisRun project=%s repo=%s pr=#%s",
                    project_id,
                    repo_full_name or "?",
                    pr_number,
                )
            else:
                # Refresh metadata that may have changed
                if pr_url:
                    run.pr_url = pr_url
                if pr_title is not None:
                    run.pr_title = pr_title
                if pr_author is not None:
                    run.pr_author = pr_author
                if latest_head_sha:
                    run.latest_head_sha = latest_head_sha
                # Only backfill repo_full_name when it was previously unknown —
                # never repoint an existing run at a different repo.
                if repo_full_name and not run.repo_full_name:
                    run.repo_full_name = repo_full_name
                session.flush()

            # Detach a plain dict snapshot so callers don't need an open session
            return _run_snapshot(run)

    @staticmethod
    def get_run(
        project_id: int,
        pr_number: int,
        repo_full_name: Optional[str] = None,
    ) -> Optional[PRAnalysisRun]:
        """Fetch the latest-sequence run (detached snapshot) or None.

        When *repo_full_name* is given the lookup is scoped to that repo so PRs
        sharing a number across repos are not conflated.
        """
        with get_db_session() as session:
            q = session.query(PRAnalysisRun)
            run = (
                _apply_repo_pr_filter(q, project_id, pr_number, repo_full_name)
                .order_by(PRAnalysisRun.run_sequence.desc())
                .first()
            )
            return _run_snapshot(run) if run else None

    @staticmethod
    def list_runs(project_id: int) -> list[PRAnalysisRun]:
        """List ALL run rows for a project (newest first).

        Returns every run sequence so the Runs tab can show both the original
        analysis and any subsequent re-runs as separate entries.
        """
        with get_db_session() as session:
            runs = (
                session.query(PRAnalysisRun)
                .filter(PRAnalysisRun.project_id == project_id)
                .order_by(PRAnalysisRun.created_at.desc())
                .all()
            )
            return [_run_snapshot(r) for r in runs]

    # ── Validation ───────────────────────────────────────────────────────────

    @staticmethod
    def can_trigger(run: Optional[PRAnalysisRun], head_sha: Optional[str] = None) -> tuple[bool, str]:
        """Return (allowed, reason).

        Rules:
        - If no existing run → allowed (first time).
        - PENDING_BASELINE / IN_PROGRESS → blocked (already running).
        - COMPLETED with matching head_sha → blocked (already up to date).
        - Everything else (NOT_RUN, FAILED, OUTDATED, or COMPLETED with stale commit) → allowed.
        """
        if run is None:
            return True, ""

        status = run.status

        if status in (s.value for s in ACTIVE_STATUSES):
            return False, f"Analysis is already {status}. Wait for it to complete."

        terminal = {s.value for s in TERMINAL_ANALYZED_STATUSES}
        if status in terminal:
            if head_sha and run.head_sha:
                if head_sha != run.head_sha:
                    return True, ""
                return False, "Analysis is already up to date for this commit."
            return False, "Already analyzed"

        return True, ""

    # ── Status transitions ────────────────────────────────────────────────────

    @staticmethod
    def set_pending_baseline(
        project_id: int,
        pr_number: int,
        baseline_task_id: str,
        repo_full_name: Optional[str] = None,
    ) -> None:
        """Mark as PENDING_BASELINE — waiting for baseline to be created."""
        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number, repo_full_name)
            if run is None:
                logger.warning(
                    "set_pending_baseline: run not found project=%s pr=#%s",
                    project_id,
                    pr_number,
                )
                return
            run.status = PRAnalysisRunStatus.PENDING_BASELINE.value
            run.baseline_task_id = baseline_task_id
            run.error_message = None
            run.updated_at = _now()
            logger.info(
                "PRAnalysisRun PENDING_BASELINE project=%s pr=#%s baseline_task=%s",
                project_id,
                pr_number,
                baseline_task_id,
            )

    @staticmethod
    def set_in_progress(
        project_id: int,
        pr_number: int,
        celery_task_id: str,
        head_sha: Optional[str] = None,
        trigger: Optional[str] = None,
        repo_full_name: Optional[str] = None,
    ) -> None:
        """Mark as IN_PROGRESS once the PR analysis Celery task is dispatched."""
        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number, repo_full_name)
            if run is None:
                logger.warning(
                    "set_in_progress: run not found project=%s pr=#%s",
                    project_id,
                    pr_number,
                )
                return
            run.status = PRAnalysisRunStatus.IN_PROGRESS.value
            run.celery_task_id = celery_task_id
            run.baseline_task_id = None  # cleared once baseline done
            run.error_message = None
            run.started_at = _now()
            run.updated_at = _now()
            if head_sha:
                run.head_sha = head_sha
            if trigger:
                run.trigger = trigger
            logger.info(
                "PRAnalysisRun IN_PROGRESS project=%s pr=#%s task=%s head_sha=%s trigger=%s",
                project_id,
                pr_number,
                celery_task_id,
                head_sha,
                trigger or "manual",
            )

    @staticmethod
    def set_completed(
        project_id: int,
        pr_number: int,
        assessment_id: Optional[int],
        head_sha: Optional[str] = None,
        repo_full_name: Optional[str] = None,
    ) -> None:
        """Mark as COMPLETED (or OUTDATED if a new commit arrived during analysis)."""
        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number, repo_full_name)
            if run is None:
                logger.warning(
                    "set_completed: run not found project=%s pr=#%s",
                    project_id,
                    pr_number,
                )
                return

            if assessment_id is None and not pr_analysis_artifact_exists(project_id, pr_number):
                run.status = PRAnalysisRunStatus.FAILED.value
                run.error_message = "Analysis artifact not found"
                run.completed_at = _now()
                run.updated_at = _now()
                logger.warning(
                    "PRAnalysisRun FAILED (no artifact) project=%s pr=#%s",
                    project_id,
                    pr_number,
                )
                return

            if head_sha:
                run.head_sha = head_sha

            # If latest_head_sha moved on while we were analyzing → OUTDATED
            if run.latest_head_sha and run.head_sha and run.latest_head_sha != run.head_sha:
                run.status = PRAnalysisRunStatus.OUTDATED.value
                logger.info(
                    "PRAnalysisRun OUTDATED (new commit during analysis) project=%s pr=#%s analyzed=%s latest=%s",
                    project_id,
                    pr_number,
                    run.head_sha,
                    run.latest_head_sha,
                )
            else:
                run.status = PRAnalysisRunStatus.COMPLETED.value
                logger.info("PRAnalysisRun COMPLETED project=%s pr=#%s", project_id, pr_number)

            run.assessment_id = assessment_id
            run.completed_at = _now()
            run.updated_at = _now()

    @staticmethod
    def annotate_run_warning(
        project_id: int,
        pr_number: int,
        warning: str,
        repo_full_name: Optional[str] = None,
    ) -> None:
        """Append a non-fatal warning to an existing run's error_message field.

        Used when analysis completes but with degraded confidence (e.g. agent
        unavailable, conservative recommendation applied).  Does not change status.
        """
        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number, repo_full_name)
            if run is None:
                return
            existing = run.error_message or ""
            run.error_message = (existing + "\n" + warning).strip()
            run.updated_at = _now()

    @staticmethod
    def set_failed(
        project_id: int,
        pr_number: int,
        error_message: str,
        repo_full_name: Optional[str] = None,
    ) -> None:
        """Mark as FAILED with error details."""
        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number, repo_full_name)
            if run is None:
                logger.warning(
                    "set_failed: run not found project=%s pr=#%s",
                    project_id,
                    pr_number,
                )
                return
            run.status = PRAnalysisRunStatus.FAILED.value
            run.error_message = error_message
            run.completed_at = _now()
            run.updated_at = _now()
            logger.info(
                "PRAnalysisRun FAILED project=%s pr=#%s: %s",
                project_id,
                pr_number,
                error_message,
            )

    @staticmethod
    def set_outdated(
        project_id: int,
        pr_number: int,
        latest_head_sha: str,
        repo_full_name: Optional[str] = None,
    ) -> None:
        """Mark COMPLETED run as OUTDATED because new commits arrived."""
        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number, repo_full_name)
            if run is None:
                return
            run.latest_head_sha = latest_head_sha
            run.status = PRAnalysisRunStatus.OUTDATED.value
            run.updated_at = _now()
            logger.info(
                "PRAnalysisRun OUTDATED project=%s pr=#%s new_sha=%s",
                project_id,
                pr_number,
                latest_head_sha,
            )

    @staticmethod
    def update_latest_sha(
        project_id: int,
        pr_number: int,
        latest_head_sha: str,
        repo_full_name: Optional[str] = None,
    ) -> None:
        """Update latest_head_sha without changing status (for NOT_RUN / FAILED)."""
        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number, repo_full_name)
            if run is None:
                return
            run.latest_head_sha = latest_head_sha
            run.updated_at = _now()

    @staticmethod
    def set_merged(project_id: int, pr_number: int, repo_full_name: Optional[str] = None) -> None:
        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number, repo_full_name)
            if run is None:
                return
            run.status = PRAnalysisRunStatus.MERGED.value
            run.updated_at = _now()
            logger.info("PRAnalysisRun MERGED project=%s pr=#%s", project_id, pr_number)

    @staticmethod
    def set_discarded(project_id: int, pr_number: int, repo_full_name: Optional[str] = None) -> None:
        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number, repo_full_name)
            if run is None:
                return
            run.status = PRAnalysisRunStatus.DISCARDED.value
            run.updated_at = _now()
            logger.info("PRAnalysisRun DISCARDED project=%s pr=#%s", project_id, pr_number)

    # ── Revoke + Restart (critical edge case) ────────────────────────────────

    @staticmethod
    def revoke_and_restart(
        project_id: int,
        pr_number: int,
        new_head_sha: str,
        org_id: int,
        repo_full_name: Optional[str] = None,
    ) -> dict:
        """Revoke the in-flight Celery task and dispatch a fresh run.

        Steps:
        1. Read current run (with lock) to get task IDs.
        2. Revoke both celery_task_id and baseline_task_id via control.revoke.
        3. Force-release the Redis pr_analysis lock.
        4. Clean up partial disk artifacts.
        5. Reset the run row and re-dispatch.

        Returns dict with ``ok`` and ``status`` keys.
        """
        # Step 1: read task IDs under lock, then reset the row
        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number, repo_full_name)
            if run is None:
                return {"ok": False, "error": "Run not found"}

            pr_task_id = run.celery_task_id
            baseline_task_id = run.baseline_task_id
            repo_full_name = run.repo_full_name
            pr_url = run.pr_url
            pr_title = run.pr_title
            pr_author = run.pr_author
            base_branch = run.base_branch

            # Step 4a: reset tracking row before re-dispatching
            run.status = PRAnalysisRunStatus.NOT_RUN.value
            run.celery_task_id = None
            run.baseline_task_id = None
            run.error_message = None
            run.started_at = None
            run.completed_at = None
            run.head_sha = new_head_sha
            run.latest_head_sha = new_head_sha
            run.updated_at = _now()

        # Step 2: revoke tasks (after session closes so DB is updated first)
        _revoke_celery_task(pr_task_id, label="PR analysis task")
        _revoke_celery_task(baseline_task_id, label="baseline task")

        # Step 3: force-release Redis locks
        _force_release_redis_lock(_build_pr_lock_key(org_id, repo_full_name, pr_number))
        _force_release_redis_lock(_build_baseline_lock_key(project_id))

        # Step 4b: clean up partial artifacts
        cleanup_partial_artifacts(project_id, pr_number)

        logger.info(
            "revoke_and_restart: revoked project=%s pr=#%s new_sha=%s",
            project_id,
            pr_number,
            new_head_sha,
        )

        # Step 5: dispatch fresh analysis
        return PRAnalysisService.dispatch_pr_analysis(
            project_id=project_id,
            pr_number=pr_number,
            org_id=org_id,
            pr_url=pr_url or "",
            pr_title=pr_title,
            pr_author=pr_author,
            repo_full_name=repo_full_name or "",
            base_branch=base_branch or "main",
            head_sha=new_head_sha,
        )

    # ── Dispatch ──────────────────────────────────────────────────────────────

    @staticmethod
    def dispatch_baseline_analysis(
        *,
        org_id: int,
        project_id: int,
        repo_full_name: str = "",
        base_branch: str = "",
        job_id: Optional[str] = None,
        chain_next: Optional[str] = None,
        chain_kwargs: Optional[dict] = None,
        chain_if_key: str = "ok",
    ) -> dict:
        """Single entry point for dispatching ``run_baseline_analysis``.

        **Self-guarding**: checks ``BaselineAnalysisRun`` before dispatching and
        returns early with ``existing=True`` if a baseline is already active for
        the project.  All callers can rely on this gate — no caller needs its own
        duplicate-baseline check.

        Handles both:
        - Direct project-level baseline runs (no chain)
        - Baseline-first-then-PR chains (set ``chain_next`` + ``chain_kwargs``)

        Returns dict with ``ok``, ``job_id``, ``celery_task_id`` (on success),
        ``existing=True`` (baseline already running), or
        ``ok=False`` + ``error``.
        """
        import uuid as _uuid

        from database.models.baseline_run_models import (
            BaselineAnalysisRun,
            BaselineRunStatus,
        )
        from tasks.pr_analysis_tasks import run_baseline_analysis

        job_id = job_id or _uuid.uuid4().hex

        # ── Dedup gate + row creation in a single atomic transaction ─────────
        # The PENDING row is written here (before Celery dispatch) so the dedup
        # check always finds it — even if the task hasn't started yet.
        # Without this a second request that arrives before the task writes its
        # own row bypasses the guard and spawns a duplicate run.
        with get_db_session() as session:
            active = _get_active_baseline_run(project_id, session)
            if active:
                logger.info(
                    "dispatch_baseline_analysis: baseline already active for project=%s job=%s — skipping",
                    project_id,
                    active.job_id,
                )
                return {
                    "ok": True,
                    "existing": True,
                    "job_id": active.job_id,
                    "celery_task_id": None,
                }

            # No active run — reserve the slot now before handing off.
            pending_run = BaselineAnalysisRun(
                project_id=project_id,
                job_id=job_id,
                status=BaselineRunStatus.PENDING.value,
                repo_full_name=repo_full_name or None,
                base_branch=base_branch or None,
            )
            session.add(pending_run)
            session.flush()

        kwargs: dict = {
            "repo_full_name": repo_full_name,
            "base_branch": base_branch,
        }
        if chain_next:
            kwargs["chain_next"] = chain_next
            kwargs["chain_if_key"] = chain_if_key
            if chain_kwargs:
                kwargs["chain_kwargs"] = chain_kwargs

        try:
            result = run_baseline_analysis.apply_async(
                args=[org_id, project_id, job_id],
                kwargs=kwargs,
                queue="analysis",
            )
        except Exception as exc:
            logger.exception(
                "dispatch_baseline_analysis failed for project=%s job=%s: %s",
                project_id,
                job_id,
                exc,
            )
            # Release the PENDING row so the slot is freed.
            _cancel_pending_baseline_run(project_id, job_id)
            return {"ok": False, "error": str(exc)}

        logger.info(
            "Dispatched baseline analysis: project=%s job=%s task=%s chain=%s",
            project_id,
            job_id,
            result.id,
            chain_next or "-",
        )
        return {"ok": True, "existing": False, "job_id": job_id, "celery_task_id": result.id}

    @staticmethod
    def get_pending_baseline_runs(project_id: int) -> list:
        """Return all PRAnalysisRun rows in PENDING_BASELINE state for a project."""
        with get_db_session() as session:
            runs = (
                session.query(PRAnalysisRun)
                .filter(
                    PRAnalysisRun.project_id == project_id,
                    PRAnalysisRun.status == PRAnalysisRunStatus.PENDING_BASELINE.value,
                )
                .all()
            )
            return [_run_snapshot(r) for r in runs]

    @staticmethod
    def is_baseline_in_progress(project_id: int) -> tuple[bool, Optional[str]]:
        """Return (True, job_id) if a baseline is already in flight for the project.

        Uses ``_get_active_baseline_run`` — the single source of truth — so the
        answer is always consistent with what ``dispatch_baseline_analysis`` checks.
        """
        with get_db_session() as session:
            active = _get_active_baseline_run(project_id, session)
            if active:
                return True, active.job_id
            return False, None

    @staticmethod
    def fail_pending_baseline_runs(project_id: int, reason: str) -> int:
        """Transition all PENDING_BASELINE runs for a project to FAILED.

        Called when baseline analysis fails so all waiting PRs are unblocked
        with a failure status instead of staying stuck forever.

        Returns the number of runs updated.
        """
        now = _now()
        with get_db_session() as session:
            runs = (
                session.query(PRAnalysisRun)
                .filter(
                    PRAnalysisRun.project_id == project_id,
                    PRAnalysisRun.status == PRAnalysisRunStatus.PENDING_BASELINE.value,
                )
                .with_for_update()
                .all()
            )
            count = 0
            for run in runs:
                run.status = PRAnalysisRunStatus.FAILED.value
                run.error_message = reason
                run.completed_at = now
                run.updated_at = now
                count += 1
                logger.warning(
                    "Marked PRAnalysisRun FAILED due to baseline failure: project=%s pr=#%s reason=%s",
                    project_id,
                    run.pr_number,
                    reason,
                )
            return count

    @staticmethod
    def dispatch_pending_pr_analyses(org_id: int, project_id: int) -> dict:
        """Fan-out: dispatch run_pr_analysis_pipeline for every PENDING_BASELINE run.

        Called after baseline completes successfully (via the fan-out Celery task
        or directly). Each waiting PR gets its own analysis task; each run
        transitions to IN_PROGRESS on successful dispatch, or FAILED on error.

        Returns {"ok": True, "dispatched": N, "failed": M}.
        """
        # Use send_task() by name to avoid a circular-import / task-not-yet-decorated
        # race: this method is called from the dispatch_pending_pr_analyses Celery
        # task (in pr_analysis_tasks.py), and importing the function object from that
        # same module while inside an executing task can return the raw undecorated
        # function instead of the registered Task object.
        from celery_app import celery

        pending_runs = PRAnalysisService.get_pending_baseline_runs(project_id)
        if not pending_runs:
            logger.info("dispatch_pending_pr_analyses: no PENDING_BASELINE runs for project=%s", project_id)
            return {"ok": True, "dispatched": 0, "failed": 0}

        dispatched = 0
        failed = 0
        for run in pending_runs:
            try:
                pr_result = celery.send_task(
                    "tasks.pr_analysis_tasks.run_pr_analysis_pipeline",
                    kwargs={
                        "org_id": org_id,
                        "project_id": project_id,
                        "repo_full_name": run.repo_full_name,
                        "pr_number": run.pr_number,
                        "pr_url": run.pr_url,
                        "base_branch": run.base_branch or "",
                        "head_sha": run.latest_head_sha,
                    },
                    queue="analysis",
                )
                PRAnalysisService.set_in_progress(
                    project_id,
                    run.pr_number,
                    pr_result.id,
                    head_sha=run.latest_head_sha,
                    repo_full_name=run.repo_full_name,
                )
                dispatched += 1
                logger.info(
                    "Fan-out dispatched PR analysis: project=%s pr=#%s task=%s",
                    project_id,
                    run.pr_number,
                    pr_result.id,
                )
            except Exception as exc:
                failed += 1
                logger.exception(
                    "Fan-out dispatch failed for project=%s pr=#%s: %s",
                    project_id,
                    run.pr_number,
                    exc,
                )
                PRAnalysisService.set_failed(
                    project_id,
                    run.pr_number,
                    f"Fan-out dispatch failed: {exc}",
                    repo_full_name=run.repo_full_name,
                )

        logger.info(
            "dispatch_pending_pr_analyses: project=%s dispatched=%d failed=%d",
            project_id,
            dispatched,
            failed,
        )
        return {"ok": True, "dispatched": dispatched, "failed": failed}

    @staticmethod
    def dispatch_pr_analysis(
        project_id: int,
        pr_number: int,
        org_id: int,
        pr_url: str,
        repo_full_name: str,
        base_branch: str,
        head_sha: Optional[str] = None,
        pr_title: Optional[str] = None,
        pr_author: Optional[str] = None,
    ) -> dict:
        """Single entry point for dispatching PR analysis.

        Checks whether a matching baseline exists. If not, checks if a baseline
        is already in flight (another PR already triggered one). If so, this PR
        simply registers as PENDING_BASELINE to be picked up when that baseline
        completes via the fan-out task. If no baseline is in flight, dispatches
        a new one with chain_next pointing at the fan-out task so all waiting
        PRs are dispatched on completion.

        Returns dict with ``ok``, ``status``, and (on error) ``error``.
        """
        from tasks.pr_analysis_tasks import (
            TASK_DISPATCH_PENDING_PR_ANALYSES,
            run_pr_analysis_pipeline,
        )

        # Ensure the tracking row exists / is up to date
        PRAnalysisService.get_or_create_run(
            project_id=project_id,
            pr_number=pr_number,
            pr_url=pr_url,
            pr_title=pr_title,
            pr_author=pr_author,
            repo_full_name=repo_full_name,
            base_branch=base_branch,
            latest_head_sha=head_sha,
        )

        needs_baseline = _needs_baseline(project_id, base_branch)

        if needs_baseline:
            # dispatch_baseline_analysis is self-guarding: it checks for an active
            # baseline internally and returns existing=True if one is already running,
            # so this call handles both "start new baseline" and "join existing" uniformly.
            dispatch = PRAnalysisService.dispatch_baseline_analysis(
                org_id=org_id,
                project_id=project_id,
                repo_full_name=repo_full_name,
                base_branch=base_branch,
                chain_next=TASK_DISPATCH_PENDING_PR_ANALYSES,
                chain_kwargs={
                    "org_id": org_id,
                    "project_id": project_id,
                },
            )
            if not dispatch.get("ok"):
                PRAnalysisService.set_failed(
                    project_id,
                    pr_number,
                    f"Dispatch failed: {dispatch.get('error')}",
                    repo_full_name=repo_full_name,
                )
                return {"ok": False, "error": dispatch.get("error")}

            baseline_job_id = dispatch["job_id"]
            PRAnalysisService.set_pending_baseline(
                project_id, pr_number, baseline_job_id, repo_full_name=repo_full_name
            )
            logger.info(
                "%s PENDING_BASELINE for project=%s pr=#%s baseline_job=%s",
                "Joined existing" if dispatch.get("existing") else "Dispatched",
                project_id,
                pr_number,
                baseline_job_id,
            )
            return {
                "ok": True,
                "status": PRAnalysisRunStatus.PENDING_BASELINE.value,
                "baseline_task_id": baseline_job_id,
            }

        try:
            pr_result = run_pr_analysis_pipeline.apply_async(
                kwargs={
                    "org_id": org_id,
                    "project_id": project_id,
                    "repo_full_name": repo_full_name,
                    "pr_number": pr_number,
                    "pr_url": pr_url,
                    "base_branch": base_branch,
                    "head_sha": head_sha,
                },
                queue="analysis",
            )
        except Exception as exc:
            logger.exception(
                "dispatch_pr_analysis failed for project=%s pr=#%s: %s",
                project_id,
                pr_number,
                exc,
            )
            PRAnalysisService.set_failed(
                project_id, pr_number, f"Dispatch failed: {exc}", repo_full_name=repo_full_name
            )
            return {"ok": False, "error": str(exc)}

        PRAnalysisService.set_in_progress(
            project_id, pr_number, pr_result.id, head_sha=head_sha, repo_full_name=repo_full_name
        )
        logger.info(
            "Dispatched IN_PROGRESS for project=%s pr=#%s task=%s",
            project_id,
            pr_number,
            pr_result.id,
        )
        return {
            "ok": True,
            "status": PRAnalysisRunStatus.IN_PROGRESS.value,
            "celery_task_id": pr_result.id,
        }

    @staticmethod
    def mark_branch_prs_outdated(
        project_id: int,
        base_branch: str,
        repo_full_name: Optional[str] = None,
    ) -> int:
        """Mark all COMPLETED PR runs for a project+base_branch as OUTDATED.

        Called when the base branch receives new commits, so existing PR
        analysis results are no longer valid against the old baseline. When
        *repo_full_name* is provided, only that repo's PRs are affected — a push
        to ``main`` in one repo must not invalidate same-named branches in
        sibling repos of the project.

        Returns the number of runs updated.
        """
        with get_db_session() as session:
            query = session.query(PRAnalysisRun).filter(
                PRAnalysisRun.project_id == project_id,
                PRAnalysisRun.base_branch == base_branch,
                PRAnalysisRun.status == PRAnalysisRunStatus.COMPLETED.value,
            )
            if repo_full_name:
                query = query.filter(PRAnalysisRun.repo_full_name == repo_full_name)
            runs = query.with_for_update().all()
            count = 0
            now = _now()
            for run in runs:
                run.status = PRAnalysisRunStatus.OUTDATED.value
                run.updated_at = now
                count += 1
            if count:
                logger.info(
                    "Marked %d PR run(s) OUTDATED for project=%s base_branch=%s",
                    count,
                    project_id,
                    base_branch,
                )
            return count

    @staticmethod
    def requeue_open_prs_after_merge(
        org_id: int,
        project_id: int,
        merged_pr_number: int,
        repo_full_name: Optional[str] = None,
    ) -> dict:
        """Re-queue all open PR runs after a PR is merged.

        Handles three cases for other open PRs:
        - COMPLETED / OUTDATED  → mark as OUTDATED, re-run with fresh baseline.
        - IN_PROGRESS           → a previous merge already triggered a re-run that
                                  is still running.  Cancel it (best-effort Celery
                                  revoke) and restart from scratch so it picks up
                                  the newest baseline after this merge.

        The merged PR itself is always skipped.
        Returns a dict with ``requeued`` and ``failed`` counts.
        """
        from tasks.pr_analysis_tasks import run_pr_analysis_pipeline

        requeued = 0
        failed = 0

        # Collect task IDs of in-progress runs so we can try to cancel them
        # after the DB update commits (avoids touching Celery inside a DB txn).
        tasks_to_revoke: list[str] = []

        with get_db_session() as session:
            eligible_statuses = [
                PRAnalysisRunStatus.COMPLETED.value,
                PRAnalysisRunStatus.OUTDATED.value,
                # Also cancel any re-run that is still in-progress from a previous
                # merge — a new merge means that run's baseline is already stale.
                PRAnalysisRunStatus.IN_PROGRESS.value,
            ]
            requeue_query = session.query(PRAnalysisRun).filter(
                PRAnalysisRun.project_id == project_id,
                PRAnalysisRun.pr_number != merged_pr_number,
                PRAnalysisRun.status.in_(eligible_statuses),
            )
            # A merge only affects the baseline of its own repo, so only that
            # repo's open PRs need re-queuing. Without this scope a merge in
            # repo B would wrongly mark repo A's same-numbered PR OUTDATED.
            if repo_full_name:
                requeue_query = requeue_query.filter(PRAnalysisRun.repo_full_name == repo_full_name)
            latest_runs = requeue_query.order_by(
                PRAnalysisRun.repo_full_name,
                PRAnalysisRun.pr_number,
                PRAnalysisRun.run_sequence.desc(),
            ).all()

            # Deduplicate — keep only the latest sequence per (repo, pr_number)
            seen: set[tuple] = set()
            runs: list[PRAnalysisRun] = []
            for r in latest_runs:
                key = (r.repo_full_name, r.pr_number)
                if key not in seen:
                    seen.add(key)
                    runs.append(r)

            runs_to_dispatch = [
                {
                    "pr_number": r.pr_number,
                    "pr_url": r.pr_url,
                    "repo_full_name": r.repo_full_name,
                    "base_branch": r.base_branch or "",
                    "head_sha": r.head_sha,
                    "pr_title": r.pr_title,
                    "pr_author": r.pr_author,
                    "source_branch": r.source_branch,
                    "next_sequence": r.run_sequence + 1,
                    "was_in_progress": r.status == PRAnalysisRunStatus.IN_PROGRESS.value,
                }
                for r in runs
            ]

            # Mark every superseded run as OUTDATED.
            # For in-progress runs we also collect their task IDs so we can
            # cancel them once the transaction commits.
            now = _now()
            for run in runs:
                if run.status == PRAnalysisRunStatus.IN_PROGRESS.value and run.celery_task_id:
                    tasks_to_revoke.append(run.celery_task_id)
                    logger.info(
                        "Marking in-progress re-run OUTDATED and scheduling revoke: "
                        "project=%s pr=#%s task=%s (superseded by new merge)",
                        project_id,
                        run.pr_number,
                        run.celery_task_id,
                    )
                run.status = PRAnalysisRunStatus.OUTDATED.value
                run.updated_at = now

        # Best-effort: try to terminate in-progress Celery tasks that are now stale.
        # We do this after the DB transaction commits so the worker sees OUTDATED
        # status even if terminate() arrives before it checks the DB.
        if tasks_to_revoke:
            try:
                from celery_app import celery as _celery_app

                for task_id in tasks_to_revoke:
                    try:
                        _celery_app.control.revoke(task_id, terminate=True, signal="SIGTERM")
                        logger.info("Revoked stale task %s (superseded by new merge)", task_id)
                    except Exception as revoke_exc:
                        logger.warning("Could not revoke task %s: %s", task_id, revoke_exc)
            except Exception as exc:
                logger.warning("Celery revoke setup failed: %s", exc)

        # Create new seq rows FIRST (before dispatching) to avoid a race where the
        # Celery worker starts and calls set_in_progress before the new row exists.
        # If _get_run_locked finds only the OUTDATED seq=N row, it would revert it
        # back to IN_PROGRESS — destroying the history we just preserved.
        for run_info in runs_to_dispatch:
            try:
                with get_db_session() as new_session:
                    new_run = PRAnalysisRun(
                        project_id=project_id,
                        pr_number=run_info["pr_number"],
                        pr_url=run_info.get("pr_url") or "",
                        pr_title=run_info.get("pr_title"),
                        pr_author=run_info.get("pr_author"),
                        source_branch=run_info.get("source_branch"),
                        repo_full_name=run_info["repo_full_name"],
                        base_branch=run_info["base_branch"] or None,
                        head_sha=run_info["head_sha"],
                        status=PRAnalysisRunStatus.IN_PROGRESS.value,
                        trigger="auto_pr_merge",
                        run_sequence=run_info["next_sequence"],
                        started_at=_now(),
                    )
                    new_session.add(new_run)
                logger.info(
                    "Created re-run row PR #%s project=%s seq=%s",
                    run_info["pr_number"],
                    project_id,
                    run_info["next_sequence"],
                )
            except Exception as exc:
                failed += 1
                logger.warning(
                    "Failed to create re-run row PR #%s for project=%s: %s",
                    run_info["pr_number"],
                    project_id,
                    exc,
                )

        # Now dispatch tasks — seq=N+1 rows already exist so set_in_progress
        # will correctly update seq=N+1 (not revert seq=N from OUTDATED).
        for run_info in runs_to_dispatch:
            try:
                task = run_pr_analysis_pipeline.apply_async(
                    kwargs={
                        "org_id": org_id,
                        "project_id": project_id,
                        "repo_full_name": run_info["repo_full_name"],
                        "pr_number": run_info["pr_number"],
                        "pr_url": run_info["pr_url"],
                        "base_branch": run_info["base_branch"],
                        "head_sha": run_info["head_sha"],
                    },
                    queue="analysis",
                )
                # Back-fill celery_task_id now that we have it
                with get_db_session() as upd_session:
                    row = (
                        upd_session.query(PRAnalysisRun)
                        .filter(
                            PRAnalysisRun.project_id == project_id,
                            PRAnalysisRun.repo_full_name == run_info["repo_full_name"],
                            PRAnalysisRun.pr_number == run_info["pr_number"],
                            PRAnalysisRun.run_sequence == run_info["next_sequence"],
                        )
                        .first()
                    )
                    if row:
                        row.celery_task_id = task.id
                requeued += 1
                action = "restarted (was in-progress)" if run_info.get("was_in_progress") else "re-queued"
                logger.info(
                    "PR #%s %s for project=%s (trigger=auto_pr_merge, task=%s, seq=%s)",
                    run_info["pr_number"],
                    action,
                    project_id,
                    task.id,
                    run_info["next_sequence"],
                )
            except Exception as exc:
                failed += 1
                logger.warning(
                    "Failed to dispatch re-run PR #%s for project=%s: %s",
                    run_info["pr_number"],
                    project_id,
                    exc,
                )

        return {"requeued": requeued, "failed": failed}

    # ── Project-level aggregates ──────────────────────────────────────────────

    @staticmethod
    def has_active_runs(project_id: int) -> bool:
        """True if any PR analysis is currently running for this project."""
        active_values = [s.value for s in ACTIVE_STATUSES]
        with get_db_session() as session:
            count = (
                session.query(PRAnalysisRun)
                .filter(
                    PRAnalysisRun.project_id == project_id,
                    PRAnalysisRun.status.in_(active_values),
                )
                .count()
            )
            return count > 0

    @staticmethod
    def reconcile_project_active_runs(project_id: int) -> int:
        """Heal stale active runs after worker restarts / lost tasks.

        For PENDING_BASELINE runs whose baseline task succeeded (fan-out missed
        them), re-dispatches the PR analysis. For runs whose baseline failed or
        were revoked, marks them FAILED. For IN_PROGRESS runs with terminal
        Celery states or timeout, marks them FAILED.

        Returns number of runs transitioned out of active states.
        """
        from services.pr_analysis_service import PRAnalysisService as _Self

        active_values = [s.value for s in ACTIVE_STATUSES]
        healed = 0
        redispatch_pr_numbers: list[int] = []
        now = _now()
        with get_db_session() as session:
            runs = (
                session.query(PRAnalysisRun)
                .filter(
                    PRAnalysisRun.project_id == project_id,
                    PRAnalysisRun.status.in_(active_values),
                )
                .with_for_update()
                .all()
            )
            for run in runs:
                is_pending_baseline = run.status == PRAnalysisRunStatus.PENDING_BASELINE.value
                task_id = (
                    (run.baseline_task_id if is_pending_baseline else run.celery_task_id)
                    or run.celery_task_id
                    or run.baseline_task_id
                )
                state = _celery_task_state(task_id)
                result = _celery_task_result(task_id) if state == "SUCCESS" else None
                stale = _is_active_run_stale(run, now=now)

                # Keep healthy active states untouched.
                if state in {"RECEIVED", "STARTED", "RETRY"}:
                    continue
                if state == "PENDING" and not stale:
                    continue

                if is_pending_baseline and state == "SUCCESS":
                    # Baseline succeeded but fan-out missed this PR — re-dispatch.
                    redispatch_pr_numbers.append(run.pr_number)
                    healed += 1
                    logger.warning(
                        "Reconcile: re-dispatching missed PR project=%s pr=#%s (baseline task=%s succeeded)",
                        project_id,
                        run.pr_number,
                        task_id,
                    )
                    continue

                if state == "SUCCESS":
                    # A PR analysis task can hit SUCCESS before the run row flips
                    # from IN_PROGRESS to COMPLETED; the UI poller must not win
                    # that race and mark the run failed.
                    if isinstance(result, dict) and result.get("ok") is False:
                        prev_status = run.status
                        run.status = PRAnalysisRunStatus.FAILED.value
                        run.completed_at = now
                        run.updated_at = now
                        run.error_message = str(
                            result.get("error") or "PR analysis task returned ok=false before finalizing run status"
                        )
                        healed += 1
                        logger.warning(
                            "Reconciled failed PRAnalysisRun project=%s pr=#%s prev_active_status=%s state=%s result_ok=%s",
                            run.project_id,
                            run.pr_number,
                            prev_status,
                            state,
                            result.get("ok"),
                        )
                        continue
                    if not stale:
                        continue
                    # Celery finished successfully but the run row stayed active — only
                    # heal to COMPLETED when assessment or on-disk artifact exists.
                    prev_status = run.status
                    if _run_has_valid_completion(run):
                        run.status = PRAnalysisRunStatus.COMPLETED.value
                        run.completed_at = now
                        run.updated_at = now
                        run.error_message = None
                        healed += 1
                        logger.warning(
                            "Reconciled SUCCESS stale PRAnalysisRun to COMPLETED project=%s pr=#%s "
                            "prev_active_status=%s task=%s (DB finalize missed)",
                            run.project_id,
                            run.pr_number,
                            prev_status,
                            task_id,
                        )
                    else:
                        run.status = PRAnalysisRunStatus.FAILED.value
                        run.completed_at = now
                        run.updated_at = now
                        run.error_message = "Artifact missing at reconcile"
                        healed += 1
                        logger.warning(
                            "Reconciled SUCCESS stale PRAnalysisRun to FAILED (no artifact) "
                            "project=%s pr=#%s prev_active_status=%s task=%s",
                            run.project_id,
                            run.pr_number,
                            prev_status,
                            task_id,
                        )
                    continue

                # Terminal/unknown/stale => mark failed so UI unblocks.
                if state in _TERMINAL_TASK_STATES or stale or state is None:
                    prev_status = run.status
                    run.status = PRAnalysisRunStatus.FAILED.value
                    run.completed_at = now
                    run.updated_at = now
                    reason = (
                        f"Auto-reconciled stale active run (task_state={state or 'UNKNOWN'}). "
                        "Likely interrupted by worker/server restart."
                    )
                    run.error_message = reason
                    healed += 1
                    logger.warning(
                        "Reconciled stale PRAnalysisRun project=%s pr=#%s prev_active_status=%s state=%s",
                        run.project_id,
                        run.pr_number,
                        prev_status,
                        state,
                    )

        # Re-dispatch outside the DB session to avoid nested transactions.
        for pr_number in redispatch_pr_numbers:
            try:
                _Self._reconcile_redispatch_pr(project_id, pr_number)
            except Exception as exc:
                logger.exception(
                    "Reconcile re-dispatch failed for project=%s pr=#%s: %s",
                    project_id,
                    pr_number,
                    exc,
                )
        return healed

    @staticmethod
    def _reconcile_redispatch_pr(project_id: int, pr_number: int) -> None:
        """Re-dispatch a single PENDING_BASELINE PR whose baseline already succeeded."""
        from tasks.pr_analysis_tasks import run_pr_analysis_pipeline

        with get_db_session() as session:
            run = _get_run_locked(session, project_id, pr_number)
            if run is None or run.status != PRAnalysisRunStatus.PENDING_BASELINE.value:
                return
            try:
                result = run_pr_analysis_pipeline.apply_async(
                    kwargs={
                        "org_id": run.org_id if hasattr(run, "org_id") else 0,
                        "project_id": project_id,
                        "repo_full_name": run.repo_full_name,
                        "pr_number": run.pr_number,
                        "pr_url": run.pr_url,
                        "base_branch": run.base_branch or "",
                        "head_sha": run.latest_head_sha,
                    },
                    queue="analysis",
                )
                run.status = PRAnalysisRunStatus.IN_PROGRESS.value
                run.celery_task_id = result.id
                run.updated_at = _now()
                logger.info(
                    "Reconcile re-dispatched PR analysis: project=%s pr=#%s task=%s",
                    project_id,
                    pr_number,
                    result.id,
                )
            except Exception as exc:
                run.status = PRAnalysisRunStatus.FAILED.value
                run.error_message = f"Reconcile re-dispatch failed: {exc}"
                run.updated_at = _now()
                logger.exception(
                    "Reconcile re-dispatch error for project=%s pr=#%s: %s",
                    project_id,
                    pr_number,
                    exc,
                )

    @staticmethod
    def reconcile_projects_active_runs(project_ids: list[int]) -> int:
        """Batch reconcile active runs for multiple projects."""
        total = 0
        for pid in project_ids:
            total += PRAnalysisService.reconcile_project_active_runs(pid)
        return total

    # ── Baseline run reconciliation ──────────────────────────────────────────

    @staticmethod
    def reconcile_project_baseline_runs(
        project_id: int,
        org_id: Optional[int] = None,
    ) -> int:
        """Heal stale active ``BaselineAnalysisRun`` rows for a project.

        Baseline rows only store ``job_id`` (no persisted Celery task id), so
        reconciliation is purely time-based: if a row has been sitting in
        ``pending``/``in_progress`` past the active timeout, mark it FAILED
        so it stops counting toward "project analyzing…" in the UI.

        Also marks stuck baseline rows as FAILED when a *newer* baseline run
        for the same project has already completed — this catches the common
        case where a prior dispatch crashed before updating its row and a
        subsequent run succeeded.

        When *org_id* is supplied and a run is stale but not superseded (i.e. no
        completed run exists yet), the baseline is automatically re-dispatched
        after the DB update commits so the project does not require a manual retry.

        Returns the number of rows healed.
        """
        from database.models.baseline_run_models import (
            BaselineAnalysisRun,
            BaselineRunStatus,
        )

        active_values = [
            BaselineRunStatus.PENDING.value,
            BaselineRunStatus.IN_PROGRESS.value,
        ]
        healed = 0
        now = _now()
        # Collect context for stale-but-not-superseded runs that need auto-redispatch.
        redispatch_jobs: list[dict] = []

        with get_db_session() as session:
            runs = (
                session.query(BaselineAnalysisRun)
                .filter(
                    BaselineAnalysisRun.project_id == project_id,
                    BaselineAnalysisRun.status.in_(active_values),
                )
                .with_for_update()
                .all()
            )
            if not runs:
                return 0

            newest_completed_at = (
                session.query(BaselineAnalysisRun.completed_at)
                .filter(
                    BaselineAnalysisRun.project_id == project_id,
                    BaselineAnalysisRun.status == BaselineRunStatus.COMPLETED.value,
                )
                .order_by(BaselineAnalysisRun.completed_at.desc())
                .limit(1)
                .scalar()
            )
            if newest_completed_at is not None and newest_completed_at.tzinfo is None:
                newest_completed_at = newest_completed_at.replace(tzinfo=timezone.utc)

            for run in runs:
                ref = run.started_at or run.updated_at or run.created_at or now
                if ref.tzinfo is None:
                    ref = ref.replace(tzinfo=timezone.utc)
                stale = (now - ref) > _ACTIVE_RECONCILE_TIMEOUT
                superseded = newest_completed_at is not None and newest_completed_at > ref
                if not (stale or superseded):
                    continue

                prev_status = run.status
                run.status = BaselineRunStatus.FAILED.value
                run.completed_at = now
                run.updated_at = now
                reason = (
                    "Auto-reconciled stale baseline run "
                    f"(superseded={'yes' if superseded else 'no'}, "
                    f"stale={'yes' if stale else 'no'}). "
                    "Likely interrupted by worker/server restart."
                )
                run.error_message = reason
                healed += 1
                logger.warning(
                    "Reconciled stale BaselineAnalysisRun id=%s project=%s prev_status=%s",
                    run.id,
                    run.project_id,
                    prev_status,
                )

                # Queue for auto-redispatch: stale + no completed run yet + org known.
                if org_id and stale and not superseded:
                    redispatch_jobs.append(
                        {
                            "repo_full_name": run.repo_full_name or "",
                            "base_branch": run.base_branch or "",
                        }
                    )

        # Re-dispatch after the session commits so the dedup gate in
        # dispatch_baseline_analysis sees the slot as free.
        # dispatch_baseline_analysis is self-guarding, so only one task starts
        # even if multiple stale rows existed.
        for job in redispatch_jobs:
            try:
                PRAnalysisService.dispatch_baseline_analysis(
                    org_id=org_id,
                    project_id=project_id,
                    repo_full_name=job["repo_full_name"],
                    base_branch=job["base_branch"],
                )
                logger.info(
                    "Auto-redispatched baseline after stale reconciliation: project=%s",
                    project_id,
                )
            except Exception as exc:
                logger.warning(
                    "Auto-redispatch after stale reconciliation failed for project=%s: %s",
                    project_id,
                    exc,
                )

        return healed

    @staticmethod
    def reconcile_projects_baseline_runs(
        project_ids: list[int],
        org_id: Optional[int] = None,
    ) -> int:
        """Batch reconcile baseline runs for multiple projects."""
        total = 0
        for pid in project_ids:
            total += PRAnalysisService.reconcile_project_baseline_runs(pid, org_id=org_id)
        return total


# ─────────────────────────────────────────────────────────────────────────────
# Private helpers
# ─────────────────────────────────────────────────────────────────────────────


def _get_run_locked(
    session: Session,
    project_id: int,
    pr_number: int,
    repo_full_name: Optional[str] = None,
) -> Optional[PRAnalysisRun]:
    """Get the latest-sequence run row with a row-level lock.

    When *repo_full_name* is provided the lookup is scoped to that repo so that
    two PRs sharing a ``pr_number`` across different repos in the same project
    are never conflated.
    """
    q = session.query(PRAnalysisRun)
    return (
        _apply_repo_pr_filter(q, project_id, pr_number, repo_full_name)
        .order_by(PRAnalysisRun.run_sequence.desc())
        .with_for_update()
        .first()
    )


def _run_snapshot(run: PRAnalysisRun) -> PRAnalysisRun:
    """Return a transient (non-ORM) object safe to use outside a session.

    We expunge and use ``make_transient`` so callers can read attributes
    freely without hitting lazy-load errors after the session closes.
    """
    from sqlalchemy.orm import make_transient
    from sqlalchemy.orm.session import object_session

    try:
        sess = object_session(run)
        if sess:
            sess.expunge(run)
    except Exception:
        pass
    try:
        make_transient(run)
    except Exception:
        pass
    return run


def _needs_baseline(project_id: int, base_branch: str) -> bool:
    """Return True if no branch-matched baseline exists for this project.

    A baseline counts as matched when:
    - the caller did not supply a branch (nothing to compare against), or
    - the stored branch equals the requested branch.

    Legacy baselines that predate branch tracking have ``stored_branch``
    empty; we no longer force a rebuild in that case to avoid redundantly
    re-running baseline analysis for every PR.
    """
    from services.threat_model_service import ThreatModelService

    baseline = ThreatModelService.get_current_baseline(project_id)
    if baseline is None:
        return True

    stored_branch = (getattr(baseline, "base_branch", "") or "").strip()
    expected_branch = (base_branch or "").strip()
    if not expected_branch or not stored_branch:
        return False
    return stored_branch != expected_branch
