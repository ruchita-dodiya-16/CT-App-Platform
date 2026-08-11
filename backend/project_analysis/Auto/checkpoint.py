"""AutoFix per-finding checkpoint and progress tracking.

After every finding completes, ``AutoFixCheckpointer.checkpoint_finding()``
is called from the parallel worker thread.  This:

1. Stores the result in the pre-allocated results list (thread-safe via Lock).
2. Writes a partial ``autofix_results.json.tmp`` and atomically renames it.
3. Updates the DB row's ``result_json``, ``heartbeat_at``, and ``progress_json``.
4. Updates the Redis job-status cache with live progress.

This ensures that even if the Celery worker is killed after the soft-time-limit,
at least the results collected so far are persisted and the DB is not stale.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class AutoFixCheckpointer:
    """Thread-safe per-finding checkpoint manager for a single AutoFix run."""

    def __init__(
        self,
        output_path: Path,
        job_id: str,
        total_findings: int,
    ) -> None:
        self.output_path = output_path
        self.job_id = job_id
        self.total_findings = total_findings

        # Pre-allocated slots; None means not yet done.
        self._results: list[dict[str, Any] | None] = [None] * total_findings
        self._lock = threading.Lock()
        self._processed_count = 0
        self._tier_counts: dict[str, int] = {"TIER_1": 0, "TIER_2": 0, "TIER_3": 0}
        self._start_time = time.monotonic()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def checkpoint_finding(self, index: int, result: dict[str, Any]) -> None:
        """Record one completed finding result and flush to disk + DB."""
        with self._lock:
            self._results[index] = result
            self._processed_count += 1
            tier = str(result.get("tier") or "").upper()
            if tier in self._tier_counts:
                self._tier_counts[tier] += 1

        # Write to disk (atomic) and update DB outside the lock to minimise
        # lock hold time — these operations are idempotent / independent.
        self._write_partial()
        self._update_db_progress()

    def finalize(self, full_report: dict[str, Any]) -> None:
        """Write the complete final report and flush all state."""
        self._write_json(self.output_path, full_report)
        self._update_db_result(full_report)
        logger.info(
            "AutoFix checkpoint finalized: job_id=%s total=%d processed=%d path=%s",
            self.job_id,
            self.total_findings,
            self._processed_count,
            self.output_path,
        )

    def get_completed_results(self) -> list[dict[str, Any]]:
        """Return a list of all completed results (preserving original order, skipping None)."""
        with self._lock:
            return [r for r in self._results if r is not None]

    def get_progress_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "processed": self._processed_count,
                "total": self.total_findings,
                "tier_counts": dict(self._tier_counts),
                "elapsed_seconds": round(time.monotonic() - self._start_time, 1),
            }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _write_partial(self) -> None:
        """Atomic write of partial results to disk."""
        with self._lock:
            completed = [r for r in self._results if r is not None]
            processed = self._processed_count

        partial_report = {
            "job_id": self.job_id,
            "total_findings": self.total_findings,
            "processed_findings": processed,
            "autofix_results": completed,
            "_partial": True,
        }
        try:
            self._write_json(self.output_path, partial_report)
        except Exception as exc:
            logger.debug("checkpoint write_partial failed job_id=%s: %s", self.job_id, exc)

    def _write_json(self, path: Path, data: dict[str, Any]) -> None:
        """Atomic write: write to .tmp then rename."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
            os.replace(tmp, path)
        except Exception:
            # If rename fails (e.g. cross-device), fall back to direct write.
            try:
                path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
            except Exception as exc:
                logger.debug("checkpoint _write_json fallback failed: %s", exc)

    def _update_db_progress(self) -> None:
        """Update heartbeat and progress in DB."""
        try:
            from services.autofix_run_service import update_progress

            with self._lock:
                processed = self._processed_count
                tier_counts = dict(self._tier_counts)
            update_progress(
                self.job_id,
                processed=processed,
                total=self.total_findings,
                tier_counts=tier_counts,
            )
        except Exception as exc:
            logger.debug("checkpoint _update_db_progress skip job_id=%s: %s", self.job_id, exc)

    def _update_db_result(self, report: dict[str, Any]) -> None:
        """Persist the final result JSON to the DB row (non-fatal)."""
        try:
            from services.autofix_run_service import update_heartbeat

            update_heartbeat(self.job_id)
        except Exception as exc:
            logger.debug("checkpoint _update_db_result heartbeat skip: %s", exc)
        try:
            from database.db import get_db_session
            from database.models.autofix_run_models import AutoFixRun

            with get_db_session() as db:
                row = db.query(AutoFixRun).filter(AutoFixRun.job_id == self.job_id).first()
                if row:
                    row.result_json = report
        except Exception as exc:
            logger.debug("checkpoint _update_db_result result_json skip: %s", exc)
