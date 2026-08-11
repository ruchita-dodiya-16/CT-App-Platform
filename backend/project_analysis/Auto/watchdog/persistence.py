"""Watchdog persistence abstraction (D1-T4).

Provides an ABC and an in-memory implementation.  A future T5 ops-pack
can add a SQLAlchemy-backed implementation without changing consumer code.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod

from project_analysis.Auto.watchdog.models import (
    MonitorResult,
    WatchdogIncident,
    WatchdogWindow,
    WindowStatus,
)


class WatchdogPersistence(ABC):
    """Storage contract for watchdog windows, results, and incidents."""

    @abstractmethod
    def save_window(self, window: WatchdogWindow) -> None: ...

    @abstractmethod
    def update_window_status(
        self,
        window_id: str,
        status: WindowStatus,
        closed_at: str | None = None,
    ) -> None: ...

    @abstractmethod
    def get_window(self, window_id: str) -> WatchdogWindow | None: ...

    @abstractmethod
    def save_monitor_result(self, window_id: str, result: MonitorResult) -> None: ...

    @abstractmethod
    def get_latest_results(self, window_id: str) -> list[MonitorResult]: ...

    @abstractmethod
    def save_incident(self, incident: WatchdogIncident) -> None: ...

    @abstractmethod
    def list_incidents(self, project_id: int) -> list[WatchdogIncident]: ...


class InMemoryWatchdogPersistence(WatchdogPersistence):
    """Thread-safe in-memory implementation for testing and single-process use."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: dict[str, WatchdogWindow] = {}
        self._results: dict[str, list[MonitorResult]] = {}
        self._incidents: list[WatchdogIncident] = []

    def save_window(self, window: WatchdogWindow) -> None:
        with self._lock:
            self._windows[window.window_id] = window

    def update_window_status(
        self,
        window_id: str,
        status: WindowStatus,
        closed_at: str | None = None,
    ) -> None:
        with self._lock:
            w = self._windows.get(window_id)
            if w is not None:
                w.status = status
                if closed_at is not None:
                    w.closed_at = closed_at

    def get_window(self, window_id: str) -> WatchdogWindow | None:
        with self._lock:
            return self._windows.get(window_id)

    def save_monitor_result(self, window_id: str, result: MonitorResult) -> None:
        with self._lock:
            self._results.setdefault(window_id, []).append(result)

    def get_latest_results(self, window_id: str) -> list[MonitorResult]:
        with self._lock:
            results = self._results.get(window_id, [])
            latest: dict[str, MonitorResult] = {}
            for r in results:
                latest[r.monitor_name] = r
            return list(latest.values())

    def save_incident(self, incident: WatchdogIncident) -> None:
        with self._lock:
            self._incidents.append(incident)

    def list_incidents(self, project_id: int) -> list[WatchdogIncident]:
        with self._lock:
            return [i for i in self._incidents if i.project_id == project_id]
