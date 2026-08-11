"""Runtime canary monitor — optional smoke-test endpoint (D1-T4)."""

from __future__ import annotations

import logging

from project_analysis.Auto.watchdog.models import MonitorResult, MonitorStatus, WatchdogWindow
from project_analysis.Auto.watchdog.monitor import WatchdogMonitor

logger = logging.getLogger(__name__)


class RuntimeCanaryMonitor(WatchdogMonitor):
    """Placeholder for a future runtime canary integration.

    When *canary_endpoint* is ``None`` (default) the monitor always returns
    ``UNKNOWN``.  Developer 2 can extend this to hit a real health endpoint.
    """

    def __init__(self, canary_endpoint: str | None = None) -> None:
        self._endpoint = canary_endpoint

    @property
    def name(self) -> str:
        return "runtime_canary"

    @property
    def is_required(self) -> bool:
        return False

    def check(self, window: WatchdogWindow) -> MonitorResult:
        if self._endpoint is None:
            return MonitorResult(
                monitor_name=self.name,
                status=MonitorStatus.UNKNOWN,
                detail="Runtime canary not configured",
            )
        return MonitorResult(
            monitor_name=self.name,
            status=MonitorStatus.UNKNOWN,
            detail="Runtime canary check not yet implemented",
        )
