"""Watchdog service — orchestrates poll loop, verdict, and dispatch (D1-T4)."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable

from project_analysis.Auto.watchdog.auto_revert import AutoRevert
from project_analysis.Auto.watchdog.models import (
    MonitorResult,
    MonitorStatus,
    WatchdogDecision,
    WatchdogIncident,
    WatchdogVerdict,
    WatchdogWindow,
    WindowStatus,
)
from project_analysis.Auto.watchdog.monitor import WatchdogMonitor
from project_analysis.Auto.watchdog.persistence import (
    InMemoryWatchdogPersistence,
    WatchdogPersistence,
)

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class WatchdogService:
    """Orchestrates the watchdog poll loop for a single window.

    Injectable ``clock_fn`` and ``sleep_fn`` allow deterministic testing
    without real sleeps.
    """

    def __init__(
        self,
        monitors: list[WatchdogMonitor],
        auto_revert: AutoRevert,
        persistence: WatchdogPersistence | None = None,
        *,
        clock_fn: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self._monitors = list(monitors)
        self._auto_revert = auto_revert
        self._persistence = persistence or InMemoryWatchdogPersistence()
        self._clock = clock_fn or time.monotonic
        self._sleep = sleep_fn or time.sleep

    # ── Public API ────────────────────────────────────────────────────

    def start_window(self, window: WatchdogWindow) -> WatchdogVerdict:
        """Run the poll loop synchronously and return the final verdict."""
        window.policy.validate()
        self._persistence.save_window(window)

        deadline = self._clock() + window.policy.window_seconds
        verdict: WatchdogVerdict | None = None

        while self._clock() < deadline:
            results = self._poll_monitors(window)
            for r in results:
                self._persistence.save_monitor_result(window.window_id, r)

            verdict = self._evaluate(window, results)
            if verdict is not None:
                break

            remaining = deadline - self._clock()
            if remaining > 0:
                self._sleep(min(window.policy.poll_interval_seconds, remaining))

        if verdict is None:
            latest = self._persistence.get_latest_results(window.window_id)
            verdict = WatchdogVerdict(
                window_id=window.window_id,
                decision=WatchdogDecision.EXPIRED_UNKNOWN_HOLDING,
                results=tuple(latest),
                reason="Watchdog window expired with pending/unknown monitors",
            )

        self._finalize(window, verdict)
        return verdict

    def start_background_window(self, window: WatchdogWindow) -> str:
        """Launch ``start_window`` in a daemon thread.  Returns ``window_id``."""
        t = threading.Thread(
            target=self._background_run,
            args=(window,),
            daemon=True,
            name=f"watchdog-{window.window_id}",
        )
        t.start()
        return window.window_id

    def get_window_status(self, window_id: str) -> WatchdogWindow | None:
        return self._persistence.get_window(window_id)

    def extend_window(self, window_id: str, extra_seconds: int) -> bool:
        """Extend a window's deadline (if still open).

        Currently updates the policy in the persisted window.  Because
        ``start_window`` uses a monotonic clock and reads policy at startup,
        this only takes effect for windows that haven't started yet or
        when a new ``start_window`` call is made.
        """
        w = self._persistence.get_window(window_id)
        if w is None or w.status != WindowStatus.OPEN:
            return False
        from dataclasses import replace

        new_policy = replace(w.policy, window_seconds=w.policy.window_seconds + extra_seconds)
        new_policy.validate()
        w.policy = new_policy
        self._persistence.save_window(w)
        return True

    def force_revert(self, window_id: str, reason: str = "manual") -> WatchdogIncident | None:
        """Immediately revert a window's PR without waiting for monitors."""
        w = self._persistence.get_window(window_id)
        if w is None:
            return None
        verdict = WatchdogVerdict(
            window_id=window_id,
            decision=WatchdogDecision.AUTO_REVERTED,
            reason=f"Force revert: {reason}",
        )
        return self._auto_revert.revert(w, verdict)

    def list_incidents(self, project_id: int) -> list[WatchdogIncident]:
        return self._persistence.list_incidents(project_id)

    def get_health(self) -> dict[str, str]:
        return {"status": "ok", "monitors": str(len(self._monitors))}

    # ── Internal ──────────────────────────────────────────────────────

    def _poll_monitors(self, window: WatchdogWindow) -> list[MonitorResult]:
        results: list[MonitorResult] = []
        for m in self._monitors:
            if not m.applies(window):
                continue
            try:
                result = m.check(window)
            except Exception as exc:
                logger.warning("Monitor %s raised: %s", m.name, exc)
                result = MonitorResult(
                    monitor_name=m.name,
                    status=MonitorStatus.UNKNOWN,
                    detail=f"Unhandled exception: {type(exc).__name__}",
                )
            results.append(result)
        return results

    def _evaluate(
        self,
        window: WatchdogWindow,
        results: list[MonitorResult],
    ) -> WatchdogVerdict | None:
        """Return a verdict if a terminal state is reached, else ``None``."""
        required_names = set(window.policy.required_monitors)
        required_results = {r.monitor_name: r for r in results if r.monitor_name in required_names}

        for name in required_names:
            r = required_results.get(name)
            if r is None:
                return None
            if r.status == MonitorStatus.RED and window.policy.revert_on_first_red:
                verdict = WatchdogVerdict(
                    window_id=window.window_id,
                    decision=WatchdogDecision.AUTO_REVERTED,
                    results=tuple(results),
                    reason=f"Required monitor {name!r} reported RED",
                )
                self._auto_revert.revert(window, verdict)
                return verdict
            if r.status in (MonitorStatus.PENDING, MonitorStatus.UNKNOWN):
                return None

        all_required_green = all(
            required_results[n].status == MonitorStatus.GREEN for n in required_names if n in required_results
        )
        if all_required_green and required_results:
            return WatchdogVerdict(
                window_id=window.window_id,
                decision=WatchdogDecision.MARK_MERGEABLE,
                results=tuple(results),
                reason="All required monitors are GREEN",
            )

        return None

    def _finalize(self, window: WatchdogWindow, verdict: WatchdogVerdict) -> None:
        now = datetime.now(timezone.utc).isoformat()
        status_map = {
            WatchdogDecision.MARK_MERGEABLE: WindowStatus.CLOSED_PASS,
            WatchdogDecision.AUTO_REVERTED: WindowStatus.CLOSED_REVERTED,
            WatchdogDecision.EXPIRED_UNKNOWN_HOLDING: WindowStatus.CLOSED_EXPIRED,
        }
        self._persistence.update_window_status(
            window.window_id,
            status_map.get(verdict.decision, WindowStatus.CLOSED_EXPIRED),
            closed_at=now,
        )

    def _background_run(self, window: WatchdogWindow) -> None:
        try:
            self.start_window(window)
        except Exception:
            logger.exception("Background watchdog failed for window %s", window.window_id)
