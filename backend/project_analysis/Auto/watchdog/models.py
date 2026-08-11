"""Typed contracts for AutoFix pre-merge watchdog (D1-T4)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class MonitorStatus(str, Enum):
    GREEN = "green"
    RED = "red"
    PENDING = "pending"
    UNKNOWN = "unknown"


class WatchdogDecision(str, Enum):
    MARK_MERGEABLE = "mark_mergeable"
    AUTO_REVERTED = "auto_reverted"
    EXPIRED_UNKNOWN_HOLDING = "expired_unknown_holding"


class WindowStatus(str, Enum):
    OPEN = "open"
    CLOSED_PASS = "closed_pass"
    CLOSED_REVERTED = "closed_reverted"
    CLOSED_EXPIRED = "closed_expired"


@dataclass(frozen=True)
class WatchdogPolicy:
    """Tuning knobs for the watchdog window."""

    window_seconds: int = 300
    poll_interval_seconds: int = 30
    revert_on_first_red: bool = True
    required_monitors: tuple[str, ...] = ("ci_status",)
    optional_monitors: tuple[str, ...] = ("static_recheck",)
    dry_run: bool = True

    def validate(self) -> None:
        if self.window_seconds <= 0:
            raise ValueError(f"window_seconds must be positive, got {self.window_seconds}")
        if self.poll_interval_seconds <= 0:
            raise ValueError(f"poll_interval_seconds must be positive, got {self.poll_interval_seconds}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_seconds": self.window_seconds,
            "poll_interval_seconds": self.poll_interval_seconds,
            "revert_on_first_red": self.revert_on_first_red,
            "required_monitors": list(self.required_monitors),
            "optional_monitors": list(self.optional_monitors),
            "dry_run": self.dry_run,
        }


@dataclass
class WatchdogWindow:
    """Represents a single watchdog observation period for one PR."""

    window_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    pr_number: int = 0
    head_sha: str = ""
    branch: str = ""
    finding_id: str = ""
    project_id: int = 0
    policy: WatchdogPolicy = field(default_factory=WatchdogPolicy)
    status: WindowStatus = WindowStatus.OPEN
    decision: WatchdogDecision | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    closed_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "pr_number": self.pr_number,
            "head_sha": self.head_sha,
            "branch": self.branch,
            "finding_id": self.finding_id,
            "project_id": self.project_id,
            "policy": self.policy.to_dict(),
            "status": self.status.value,
            "decision": self.decision.value if self.decision else None,
            "created_at": self.created_at,
            "closed_at": self.closed_at,
        }


@dataclass(frozen=True)
class MonitorResult:
    """One monitor's assessment at a single poll tick."""

    monitor_name: str
    status: MonitorStatus
    detail: str = ""
    raw: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "monitor_name": self.monitor_name,
            "status": self.status.value,
            "detail": self.detail,
            "timestamp": self.timestamp,
        }


@dataclass(frozen=True)
class WatchdogVerdict:
    """Aggregated outcome from all monitors in a window."""

    window_id: str
    decision: WatchdogDecision
    results: tuple[MonitorResult, ...] = ()
    reason: str = ""
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "decision": self.decision.value,
            "results": [r.to_dict() for r in self.results],
            "reason": self.reason,
            "timestamp": self.timestamp,
        }


@dataclass
class WatchdogIncident:
    """Record of a watchdog-triggered revert or hold."""

    incident_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    window_id: str = ""
    pr_number: int = 0
    head_sha: str = ""
    branch: str = ""
    finding_id: str = ""
    project_id: int = 0
    verdict: WatchdogVerdict | None = None
    revert_status: str = "pending"
    revert_error: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id,
            "window_id": self.window_id,
            "pr_number": self.pr_number,
            "head_sha": self.head_sha,
            "branch": self.branch,
            "finding_id": self.finding_id,
            "project_id": self.project_id,
            "verdict": self.verdict.to_dict() if self.verdict else None,
            "revert_status": self.revert_status,
            "revert_error": self.revert_error,
            "created_at": self.created_at,
        }
