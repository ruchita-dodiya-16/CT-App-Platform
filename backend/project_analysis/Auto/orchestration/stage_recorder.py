"""Per-finding stage timing and status recording."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from project_analysis.Auto.orchestration.models import STAGE_ORDER, StageResult, StageStatus


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class StageRecorder:
    """Records stage lifecycle for one finding."""

    def __init__(self, enabled: bool = True) -> None:
        self._enabled = enabled
        self._stages: list[StageResult] = []
        self._active_name: str | None = None
        self._active_started_wall: str = ""
        self._active_started_mono: float = 0.0

    def start_stage(self, name: str) -> None:
        if not self._enabled:
            return
        self._active_name = name
        self._active_started_wall = _utc_iso()
        self._active_started_mono = time.perf_counter()

    def finish_stage(
        self,
        name: str,
        status: StageStatus,
        *,
        error: str = "",
        warnings: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if not self._enabled:
            return
        ended_wall = _utc_iso()
        duration_ms = 0.0
        if self._active_name == name:
            duration_ms = (time.perf_counter() - self._active_started_mono) * 1000.0
        else:
            # finish called without matching start — still record
            pass
        self._stages.append(
            StageResult(
                stage_name=name,
                status=status,
                started_at=self._active_started_wall if self._active_name == name else ended_wall,
                ended_at=ended_wall,
                duration_ms=duration_ms,
                error=error,
                warnings=list(warnings or []),
                metadata=dict(metadata or {}),
            )
        )
        if self._active_name == name:
            self._active_name = None

    def skip_stage(self, name: str, reason: str) -> None:
        if not self._enabled:
            return
        now = _utc_iso()
        self._stages.append(
            StageResult(
                stage_name=name,
                status=StageStatus.SKIPPED,
                started_at=now,
                ended_at=now,
                duration_ms=0.0,
                error="",
                warnings=[],
                metadata={"reason": reason},
            )
        )

    def mark_remaining_cancelled(self, from_stage: str, reason: str) -> None:
        if not self._enabled:
            return
        seen = False
        for sname in STAGE_ORDER:
            if sname == from_stage:
                seen = True
                continue
            if not seen:
                continue
            if any(s.stage_name == sname for s in self._stages):
                continue
            now = _utc_iso()
            self._stages.append(
                StageResult(
                    stage_name=sname,
                    status=StageStatus.CANCELLED,
                    started_at=now,
                    ended_at=now,
                    duration_ms=0.0,
                    error="",
                    warnings=[],
                    metadata={"reason": reason},
                )
            )

    def get_results(self) -> list[StageResult]:
        return list(self._stages)
