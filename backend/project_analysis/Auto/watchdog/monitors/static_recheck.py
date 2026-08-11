"""Static recheck monitor — re-runs validation on the patched file (D1-T4)."""

from __future__ import annotations

import logging
from typing import Any, Callable

from project_analysis.Auto.watchdog.models import MonitorResult, MonitorStatus, WatchdogWindow
from project_analysis.Auto.watchdog.monitor import WatchdogMonitor

logger = logging.getLogger(__name__)


class StaticRecheckMonitor(WatchdogMonitor):
    """Wraps ``run_strict_validation`` (or any callable with the same
    signature) to re-verify the patched file passes static checks.

    The *validation_fn* must accept ``(source: str, language: str)`` and
    return a dict with at least ``{"syntax": bool, "static": bool}``.
    When *validation_fn* is ``None`` the monitor returns UNKNOWN.
    """

    def __init__(
        self,
        validation_fn: Callable[..., dict[str, Any]] | None = None,
        patched_source: str = "",
        language: str = "",
    ) -> None:
        self._validate = validation_fn
        self._source = patched_source
        self._language = language

    @property
    def name(self) -> str:
        return "static_recheck"

    @property
    def is_required(self) -> bool:
        return False

    def check(self, window: WatchdogWindow) -> MonitorResult:
        if self._validate is None:
            return MonitorResult(
                monitor_name=self.name,
                status=MonitorStatus.UNKNOWN,
                detail="Static validation function not configured",
            )
        try:
            result = self._validate(self._source, self._language)
            syntax_ok = bool(result.get("syntax", True))
            static_ok = bool(result.get("static", True))
            if syntax_ok and static_ok:
                return MonitorResult(
                    monitor_name=self.name,
                    status=MonitorStatus.GREEN,
                    detail="Static recheck passed",
                )
            return MonitorResult(
                monitor_name=self.name,
                status=MonitorStatus.RED,
                detail=f"Static recheck failed: syntax={syntax_ok}, static={static_ok}",
            )
        except Exception as exc:
            logger.warning("StaticRecheckMonitor error: %s", exc)
            return MonitorResult(
                monitor_name=self.name,
                status=MonitorStatus.UNKNOWN,
                detail=f"Validation error: {type(exc).__name__}",
            )
