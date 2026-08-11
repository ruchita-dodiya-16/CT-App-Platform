"""CI status monitor — watches GitHub check runs and commit statuses (D1-T4)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from project_analysis.Auto.watchdog.models import MonitorResult, MonitorStatus, WatchdogWindow
from project_analysis.Auto.watchdog.monitor import WatchdogMonitor

if TYPE_CHECKING:
    from project_analysis.Auto.github.client import GitHubClient

logger = logging.getLogger(__name__)

_CHECK_GREEN_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})
_CHECK_RED_CONCLUSIONS = frozenset({"failure", "cancelled", "timed_out", "action_required"})
_STATUS_GREEN = frozenset({"success"})
_STATUS_RED = frozenset({"failure", "error"})


class CIStatusMonitor(WatchdogMonitor):
    """Polls GitHub Check Runs + Combined Status via the T3 ``GitHubClient``."""

    def __init__(self, github_client: GitHubClient) -> None:
        self._client = github_client

    @property
    def name(self) -> str:
        return "ci_status"

    def check(self, window: WatchdogWindow) -> MonitorResult:
        try:
            return self._do_check(window)
        except Exception as exc:
            logger.warning("CIStatusMonitor error for window %s: %s", window.window_id, exc)
            return MonitorResult(
                monitor_name=self.name,
                status=MonitorStatus.UNKNOWN,
                detail=f"GitHub API error: {type(exc).__name__}",
            )

    def _do_check(self, window: WatchdogWindow) -> MonitorResult:
        ref = window.head_sha
        if not ref:
            return MonitorResult(
                monitor_name=self.name,
                status=MonitorStatus.UNKNOWN,
                detail="No head_sha available",
            )

        check_runs = self._client.get_check_runs(ref)
        combined = self._client.get_combined_status(ref)

        if not check_runs and combined.total_count == 0:
            return MonitorResult(
                monitor_name=self.name,
                status=MonitorStatus.UNKNOWN,
                detail="No checks or statuses reported yet",
            )

        has_red = False
        has_pending = False

        for cr in check_runs:
            if cr.status != "completed":
                has_pending = True
                continue
            conclusion = cr.conclusion.lower()
            if conclusion in _CHECK_RED_CONCLUSIONS:
                has_red = True
            elif conclusion not in _CHECK_GREEN_CONCLUSIONS:
                has_pending = True

        for s in combined.statuses:
            state = str(s.get("state", "")).lower()
            if state in _STATUS_RED:
                has_red = True
            elif state == "pending":
                has_pending = True
            elif state not in _STATUS_GREEN:
                has_pending = True

        if has_red:
            return MonitorResult(
                monitor_name=self.name,
                status=MonitorStatus.RED,
                detail="One or more CI checks failed",
                raw={"check_runs": len(check_runs), "statuses": combined.total_count},
            )
        if has_pending:
            return MonitorResult(
                monitor_name=self.name,
                status=MonitorStatus.PENDING,
                detail="CI checks still running",
                raw={"check_runs": len(check_runs), "statuses": combined.total_count},
            )
        return MonitorResult(
            monitor_name=self.name,
            status=MonitorStatus.GREEN,
            detail="All CI checks passed",
            raw={"check_runs": len(check_runs), "statuses": combined.total_count},
        )
