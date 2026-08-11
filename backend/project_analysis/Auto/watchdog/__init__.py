"""Pre-merge watchdog and auto-revert infrastructure for AutoFix (D1-T4)."""

from project_analysis.Auto.watchdog.auto_revert import AutoRevert
from project_analysis.Auto.watchdog.config import WatchdogConfigError, watchdog_policy_from_env
from project_analysis.Auto.watchdog.models import (
    MonitorResult,
    MonitorStatus,
    WatchdogDecision,
    WatchdogIncident,
    WatchdogPolicy,
    WatchdogVerdict,
    WatchdogWindow,
    WindowStatus,
)
from project_analysis.Auto.watchdog.monitor import WatchdogMonitor
from project_analysis.Auto.watchdog.monitors import (
    CIStatusMonitor,
    ExploitReprobeMonitor,
    RuntimeCanaryMonitor,
    StaticRecheckMonitor,
)
from project_analysis.Auto.watchdog.persistence import (
    InMemoryWatchdogPersistence,
    WatchdogPersistence,
)
from project_analysis.Auto.watchdog.service import WatchdogService

__all__ = [
    "AutoRevert",
    "CIStatusMonitor",
    "ExploitReprobeMonitor",
    "InMemoryWatchdogPersistence",
    "MonitorResult",
    "MonitorStatus",
    "RuntimeCanaryMonitor",
    "StaticRecheckMonitor",
    "WatchdogConfigError",
    "WatchdogDecision",
    "WatchdogIncident",
    "WatchdogMonitor",
    "WatchdogPersistence",
    "WatchdogPolicy",
    "WatchdogService",
    "WatchdogVerdict",
    "WatchdogWindow",
    "WindowStatus",
    "watchdog_policy_from_env",
]
