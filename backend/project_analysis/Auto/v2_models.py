"""V2 exploit-aware remediation models (AutoFix V2)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class ControlPoint(str, Enum):
    CONFIG = "CONFIG"
    AUTH = "AUTH"
    INPUT = "INPUT"
    OUTPUT = "OUTPUT"
    STATE = "STATE"
    NETWORK = "NETWORK"


class ExploitType(str, Enum):
    AUTH_BYPASS = "AUTH_BYPASS"
    DATA_LEAK = "DATA_LEAK"
    CSRF = "CSRF"
    RCE = "RCE"
    MISCONFIG = "MISCONFIG"
    OTHER = "OTHER"


class FixStrategy(str, Enum):
    CONFIG_EXTERNALIZATION = "CONFIG_EXTERNALIZATION"
    ADD_AUTH_GUARD = "ADD_AUTH_GUARD"
    ADD_OWNERSHIP_CHECK = "ADD_OWNERSHIP_CHECK"
    SANITIZE_INPUT = "SANITIZE_INPUT"
    ENCODE_OUTPUT = "ENCODE_OUTPUT"
    HARDEN_CONFIG = "HARDEN_CONFIG"
    ADD_RATE_LIMIT = "ADD_RATE_LIMIT"
    ADD_VALIDATION = "ADD_VALIDATION"
    ENFORCE_HTTPS = "ENFORCE_HTTPS"
    ADD_AUDIT_LOG = "ADD_AUDIT_LOG"
    BREAK_DATA_FLOW = "BREAK_DATA_FLOW"


class ExploitReplayStatus(str, Enum):
    """Tri-state exploit replay outcome."""

    BLOCKED = "BLOCKED"
    NOT_BLOCKED = "NOT_BLOCKED"
    UNKNOWN = "UNKNOWN"


class FixIntentAction(str, Enum):
    MOVE_TO_ENV = "MOVE_TO_ENV"
    ADD_AUTH_CHECK = "ADD_AUTH_CHECK"
    ADD_OWNERSHIP_CHECK = "ADD_OWNERSHIP_CHECK"
    RESTRICT_CORS = "RESTRICT_CORS"
    SANITIZE_INPUT = "SANITIZE_INPUT"
    ENCODE_OUTPUT = "ENCODE_OUTPUT"
    VALIDATE_RANGE = "VALIDATE_RANGE"
    ADD_VALIDATION = "ADD_VALIDATION"
    ADD_RATE_LIMIT = "ADD_RATE_LIMIT"
    ENFORCE_HTTPS = "ENFORCE_HTTPS"
    ADD_AUDIT_LOG = "ADD_AUDIT_LOG"
    BREAK_DATA_FLOW = "BREAK_DATA_FLOW"
    HARDEN_SESSION_STORAGE = "HARDEN_SESSION_STORAGE"
    GENERIC_MINIMAL_FIX = "GENERIC_MINIMAL_FIX"


@dataclass(frozen=True)
class ExploitContext:
    finding_id: str
    entry_point: str
    attack_path: tuple[str, ...]
    sink: str
    exploit: Any
    locations: tuple[dict[str, Any], ...]
    evidence: Any
    control_point: ControlPoint
    exploit_type: ExploitType
    critical_step: str
    title: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "entry_point": self.entry_point,
            "attack_path": list(self.attack_path),
            "sink": self.sink,
            "exploit": self.exploit,
            "locations": list(self.locations),
            "evidence": self.evidence,
            "control_point": self.control_point.value,
            "exploit_type": self.exploit_type.value,
            "critical_step": self.critical_step,
            "title": self.title,
        }


@dataclass(frozen=True)
class FixPlan:
    strategy: FixStrategy
    control_point: ControlPoint
    fix_targets: tuple[str, ...]
    reasoning: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy.value,
            "control_point": self.control_point.value,
            "fix_targets": list(self.fix_targets),
            "reasoning": self.reasoning,
        }


@dataclass(frozen=True)
class FixIntent:
    action: FixIntentAction
    target: str
    location: dict[str, Any]
    constraints: tuple[str, ...] = ()
    invariants: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action.value,
            "target": self.target,
            "location": dict(self.location),
            "constraints": list(self.constraints),
            "invariants": list(self.invariants),
        }


@dataclass(frozen=True)
class ExploitValidation:
    status: ExploitReplayStatus
    confidence: float

    @property
    def exploit_blocked(self) -> bool:
        return self.status == ExploitReplayStatus.BLOCKED

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "confidence": self.confidence,
            "exploit_blocked": self.exploit_blocked,
        }


DEFAULT_CONSTRAINTS: tuple[str, ...] = (
    "must not break existing functionality",
    "minimal diff",
    "preserve imports if possible",
)

DEFAULT_INVARIANTS: tuple[str, ...] = (
    "auth must still work",
    "no insecure fallback",
    "no unrelated code change",
)
