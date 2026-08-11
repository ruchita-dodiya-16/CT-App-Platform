"""Persistence and helpers for standalone AutoFix runs."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from core.job_cache import cache_job_status, get_cached_job_status
from database.db import get_db_session
from database.models.autofix_run_models import AutoFixAudit, AutoFixRun, AutoFixRunStatus

logger = logging.getLogger(__name__)

_AUTOFIX_LOCK_KEY = "autofix:run:{project_id}"


def new_job_id() -> str:
    return uuid.uuid4().hex


def autofix_lock_key(project_id: int) -> str:
    return _AUTOFIX_LOCK_KEY.format(project_id=project_id)


def create_run(project_id: int, job_id: str | None = None) -> str:
    job_id = job_id or new_job_id()
    now = datetime.now(timezone.utc)
    try:
        with get_db_session() as db:
            row = AutoFixRun(
                project_id=project_id,
                job_id=job_id,
                status=AutoFixRunStatus.PENDING.value,
                started_at=now,
            )
            db.add(row)
    except Exception as exc:
        logger.warning("Could not persist AutoFixRun row (table may be missing): %s", exc)
    cache_job_status(job_id, "PENDING", 0, "AutoFix queued")
    return job_id


def mark_running(job_id: str) -> None:
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == job_id).first()
            if row:
                row.status = AutoFixRunStatus.RUNNING.value
                row.started_at = row.started_at or datetime.now(timezone.utc)
    except Exception as exc:
        logger.debug("mark_running DB skip: %s", exc)
    cache_job_status(job_id, "RUNNING", 10, "AutoFix running")


def mark_completed(job_id: str, result: dict[str, Any]) -> None:
    now = datetime.now(timezone.utc)
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == job_id).first()
            if row:
                row.status = AutoFixRunStatus.COMPLETED.value
                row.completed_at = now
                row.result_json = result
    except Exception as exc:
        logger.debug("mark_completed DB skip: %s", exc)
    cache_job_status(job_id, "SUCCESS", 100, "AutoFix completed")


def mark_failed(job_id: str, error: str) -> None:
    now = datetime.now(timezone.utc)
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == job_id).first()
            if row:
                row.status = AutoFixRunStatus.FAILED.value
                row.completed_at = now
                row.error_message = error[:4000]
    except Exception as exc:
        logger.debug("mark_failed DB skip: %s", exc)
    cache_job_status(job_id, "FAILURE", 0, error[:500])


def mark_timeout_partial(job_id: str, partial_result: dict[str, Any]) -> None:
    """Mark run as timeout_partial with whatever partial results were collected."""
    now = datetime.now(timezone.utc)
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == job_id).first()
            if row:
                row.status = AutoFixRunStatus.TIMEOUT_PARTIAL.value
                row.completed_at = now
                row.result_json = partial_result
                row.heartbeat_at = now
    except Exception as exc:
        logger.debug("mark_timeout_partial DB skip: %s", exc)
    cache_job_status(job_id, "TIMEOUT_PARTIAL", 0, "AutoFix timed out — partial results saved")


def mark_completed_merge_pending_ci(job_id: str, result: dict[str, Any]) -> None:
    """Mark run as completed but with one or more merges awaiting CI."""
    now = datetime.now(timezone.utc)
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == job_id).first()
            if row:
                row.status = AutoFixRunStatus.COMPLETED_MERGE_PENDING_CI.value
                row.completed_at = now
                row.result_json = result
    except Exception as exc:
        logger.debug("mark_completed_merge_pending_ci DB skip: %s", exc)
    cache_job_status(job_id, "COMPLETED_MERGE_PENDING_CI", 100, "AutoFix completed — merges pending CI")


def update_heartbeat(job_id: str, progress: dict[str, Any] | None = None) -> None:
    """Update the heartbeat timestamp and optional live progress snapshot."""
    now = datetime.now(timezone.utc)
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == job_id).first()
            if row:
                row.heartbeat_at = now
                if progress is not None:
                    row.progress_json = progress
    except Exception as exc:
        logger.debug("update_heartbeat DB skip: %s", exc)


def update_progress(
    job_id: str,
    processed: int,
    total: int,
    tier_counts: dict[str, int] | None = None,
) -> None:
    """Update live progress counters visible on the status endpoint."""
    pct = min(99, int(processed * 100 / max(total, 1)))
    msg = f"AutoFix: {processed}/{total} findings processed"
    progress = {"processed": processed, "total": total, "tier_counts": tier_counts or {}}
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == job_id).first()
            if row:
                row.heartbeat_at = datetime.now(timezone.utc)
                row.progress_json = progress
    except Exception as exc:
        logger.debug("update_progress DB skip: %s", exc)
    cache_job_status(job_id, "RUNNING", pct, msg)


def reconcile_stale_runs(threshold_seconds: int = 660) -> int:
    """Mark stuck RUNNING rows as failed_stale_worker_lost.

    A run is considered stale when its ``heartbeat_at`` (or ``started_at`` as
    fallback) is older than *threshold_seconds* seconds and the status is still
    ``running``.  Returns the number of rows updated.
    """
    from datetime import timedelta

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=threshold_seconds)
    updated = 0
    try:
        with get_db_session() as db:
            rows = (
                db.query(AutoFixRun)
                .filter(AutoFixRun.status == AutoFixRunStatus.RUNNING.value)
                .all()
            )
            for row in rows:
                last_alive = row.heartbeat_at or row.started_at
                if last_alive is not None and last_alive.replace(tzinfo=timezone.utc) < cutoff:
                    row.status = AutoFixRunStatus.FAILED_STALE_WORKER_LOST.value
                    row.completed_at = now
                    row.error_message = "Worker lost or task killed without cleanup"
                    cache_job_status(row.job_id, "FAILURE", 0, "AutoFix worker lost")
                    updated += 1
        logger.info("reconcile_stale_runs: marked %d stale run(s) as failed_stale_worker_lost", updated)
    except Exception as exc:
        logger.debug("reconcile_stale_runs DB skip: %s", exc)
    return updated


def _load_disk_autofix_result(project_id: int, job_id: str | None = None) -> dict[str, Any] | None:
    """Load autofix_results.json from the project workspace when DB row is missing."""
    try:
        from project_analysis.workspace import analysis_root

        path = analysis_root(project_id) / "autofix_results.json"
        if not path.is_file():
            return None
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        file_run_id = data.get("run_id")
        if job_id and file_run_id and file_run_id != job_id:
            return None
        return data
    except Exception as exc:
        logger.debug("_load_disk_autofix_result skip: %s", exc)
        return None


def get_run_status(project_id: int, job_id: str | None = None) -> dict[str, Any]:
    cached = get_cached_job_status(job_id) if job_id else None
    if cached:
        payload: dict[str, Any] = {
            "job_id": job_id,
            "state": cached.get("status", "UNKNOWN"),
            "progress": cached.get("progress", 0),
            "message": cached.get("message"),
        }
        if cached.get("status") in ("SUCCESS", "FAILURE", "TIMEOUT_PARTIAL", "COMPLETED_MERGE_PENDING_CI"):
            disk = _load_disk_autofix_result(project_id, job_id)
            if disk:
                payload["result"] = disk
        return payload

    try:
        with get_db_session() as db:
            q = db.query(AutoFixRun).filter(AutoFixRun.project_id == project_id)
            if job_id:
                q = q.filter(AutoFixRun.job_id == job_id)
            row = q.order_by(AutoFixRun.created_at.desc()).first()
            if row:
                state_map = {
                    AutoFixRunStatus.PENDING.value: "PENDING",
                    AutoFixRunStatus.RUNNING.value: "RUNNING",
                    AutoFixRunStatus.COMPLETED.value: "SUCCESS",
                    AutoFixRunStatus.FAILED.value: "FAILURE",
                    AutoFixRunStatus.COMPLETED_MERGE_PENDING_CI.value: "COMPLETED_MERGE_PENDING_CI",
                    AutoFixRunStatus.TIMEOUT_PARTIAL.value: "TIMEOUT_PARTIAL",
                    AutoFixRunStatus.FAILED_TIMEOUT.value: "FAILURE",
                    AutoFixRunStatus.FAILED_STALE_WORKER_LOST.value: "FAILURE",
                }
                return {
                    "job_id": row.job_id,
                    "state": state_map.get(row.status, row.status.upper()),
                    "progress": 100 if row.status == AutoFixRunStatus.COMPLETED.value else 0,
                    "message": row.error_message,
                    "result": row.result_json,
                }
    except Exception as exc:
        logger.debug("get_run_status DB skip: %s", exc)

    disk = _load_disk_autofix_result(project_id, job_id)
    if disk:
        return {
            "job_id": job_id or disk.get("run_id"),
            "state": "SUCCESS",
            "progress": 100,
            "message": "AutoFix completed",
            "result": disk,
        }

    return {"job_id": job_id, "state": "PENDING", "progress": 0, "message": None}


def load_run_result(run_id: str) -> Optional[dict[str, Any]]:
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == run_id).first()
            if row and row.result_json:
                return dict(row.result_json)
    except Exception as exc:
        logger.debug("load_run_result skip: %s", exc)
    return None


def log_audit(
    *,
    project_id: int,
    run_id: str,
    action: str,
    pr_number: int | None = None,
    sha: str | None = None,
    revert_sha: str | None = None,
    actor: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    try:
        with get_db_session() as db:
            db.add(
                AutoFixAudit(
                    project_id=project_id,
                    run_id=run_id,
                    action=action,
                    pr_number=pr_number,
                    sha=sha,
                    revert_sha=revert_sha,
                    actor=actor,
                    detail_json=detail,
                )
            )
    except Exception as exc:
        logger.debug("log_audit skip: %s", exc)


def collect_merge_shas_from_report(report: dict[str, Any]) -> list[str]:
    shas: list[str] = []
    for item in report.get("autofix_results") or []:
        meta = item.get("metadata") or {}
        if meta.get("merge_status") == "merged":
            sha = str(meta.get("merge_sha") or "").strip()
            if sha:
                shas.append(sha)
    return shas


def patch_autofix_finding_metadata(
    run_id: str,
    finding_id: str,
    mutator: Callable[[dict[str, Any]], None],
) -> bool:
    """Atomically apply *mutator* to the metadata of one finding in result_json.

    Loads the stored JSONB, calls ``mutator(metadata_dict)`` in-place, then
    writes back the whole result_json in a single transaction.  Returns True
    on success, False when the run/finding is not found or DB is unavailable.
    """
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == run_id).first()
            if row is None or not row.result_json:
                return False
            # Work on a mutable deep-copy to avoid mutating the JSONB proxy.
            import copy

            report = copy.deepcopy(dict(row.result_json))
            for item in report.get("autofix_results") or []:
                if str(item.get("finding_id") or "") == finding_id:
                    meta = item.setdefault("metadata", {})
                    mutator(meta)
                    row.result_json = report
                    return True
            return False
    except Exception as exc:
        logger.debug("patch_autofix_finding_metadata skip run_id=%s: %s", run_id, exc)
        return False


def collect_tier2_pending_ids(report: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    for item in report.get("autofix_results") or []:
        if str(item.get("tier") or "").upper() != "TIER_2":
            continue
        meta = item.get("metadata") or {}
        if meta.get("manual_approval_required"):
            fid = str(item.get("finding_id") or "").strip()
            if fid:
                ids.append(fid)
    return ids
