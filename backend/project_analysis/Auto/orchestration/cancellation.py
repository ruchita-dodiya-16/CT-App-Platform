"""Cancellation support for orchestrated AutoFix runs."""

from __future__ import annotations

import threading


class CancelledError(Exception):
    """Raised when an orchestrated operation is cancelled."""


class CancellationToken:
    """Thread-safe cancellation flag for orchestration."""

    def __init__(self) -> None:
        self._event = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()

    def check_cancelled(self) -> None:
        if self.cancelled:
            raise CancelledError("Operation was cancelled")
