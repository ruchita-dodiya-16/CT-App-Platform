"""Base class for watchdog monitors (D1-T4)."""

from __future__ import annotations

from abc import ABC, abstractmethod

from project_analysis.Auto.watchdog.models import MonitorResult, WatchdogWindow


class WatchdogMonitor(ABC):
    """A single check that evaluates health of an autofix PR."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique monitor identifier, e.g. ``ci_status``."""
        ...

    def applies(self, window: WatchdogWindow) -> bool:
        """Return ``True`` if this monitor should run for *window*.

        Default implementation returns ``True`` when :pyattr:`name` appears
        in the policy's required or optional monitor lists.
        """
        return self.name in window.policy.required_monitors or self.name in window.policy.optional_monitors

    @abstractmethod
    def check(self, window: WatchdogWindow) -> MonitorResult:
        """Execute the check and return a single result.

        Implementations MUST NOT raise — return ``MonitorStatus.UNKNOWN``
        with a descriptive ``detail`` on failure.
        """
        ...

    @property
    def is_required(self) -> bool:
        """Override in subclasses if a monitor is always optional."""
        return True
