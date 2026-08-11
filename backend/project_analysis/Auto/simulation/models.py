"""Structured data models for the AutoFix patch simulation subsystem.

These interfaces define the contract between the repair loop, the simulation
agent, and the AutoFix engine.  All fields are designed for audit logging.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class EndpointSimulationResult:
    """Per-endpoint check result from the simulation agent."""

    endpoint: str
    method: str = "GET"
    status_code_before: int | None = None
    status_code_after: int | None = None
    output_changed: bool = False
    security_status: str = "unknown"  # "fixed" | "still_vulnerable" | "new_risk" | "unknown"
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "endpoint": self.endpoint,
            "method": self.method,
            "status_code_before": self.status_code_before,
            "status_code_after": self.status_code_after,
            "output_changed": self.output_changed,
            "security_status": self.security_status,
            "notes": self.notes,
        }


@dataclass
class BehaviorCompatibilityResult:
    """Result of a behavior-compatibility check for a single function or flow."""

    name: str
    compatible: bool
    changed_outputs: list[str] = field(default_factory=list)
    new_exceptions: list[str] = field(default_factory=list)
    business_logic_preserved: bool = True
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "compatible": self.compatible,
            "changed_outputs": self.changed_outputs,
            "new_exceptions": self.new_exceptions,
            "business_logic_preserved": self.business_logic_preserved,
            "notes": self.notes,
        }


@dataclass
class SimulationFinding:
    """A single issue found during simulation that should be communicated back."""

    severity: str  # "critical" | "high" | "medium" | "low" | "info"
    category: str  # "regression" | "new_risk" | "behavior_change" | "test_failure" | etc.
    description: str
    file_path: str = ""
    line_number: int | None = None
    suggested_fix: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "category": self.category,
            "description": self.description,
            "file_path": self.file_path,
            "line_number": self.line_number,
            "suggested_fix": self.suggested_fix,
        }


@dataclass
class PatchSimulationRequest:
    """Input to the simulation agent or repair loop simulator."""

    finding_id: str
    source_file: str
    language: str
    original_code: str
    patched_code: str
    patch_diff: str
    fix_intent: str = ""
    threat_type: str = ""
    exploit_type: str = ""
    control_point: str = ""
    workspace_root: str = ""
    attempt_number: int = 1
    max_attempts: int = 2
    prior_simulation_feedback: str = ""
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "source_file": self.source_file,
            "language": self.language,
            "patch_diff_lines": len(self.patch_diff.splitlines()),
            "fix_intent": self.fix_intent,
            "threat_type": self.threat_type,
            "exploit_type": self.exploit_type,
            "control_point": self.control_point,
            "attempt_number": self.attempt_number,
            "max_attempts": self.max_attempts,
            "has_prior_feedback": bool(self.prior_simulation_feedback),
        }


@dataclass
class PatchSimulationResult:
    """Structured result returned by the simulation agent for one patch attempt.

    All fields are safe for audit logging — no secrets, no full code blobs.
    """

    # Overall verdict.
    passed: bool
    confidence: float  # 0.0 – 1.0

    # Behavior checks.
    behavior_preserved: bool
    output_changed: bool
    business_logic_integrity: bool

    # Security checks.
    security_fixed: bool
    new_risks: list[str] = field(default_factory=list)

    # Endpoint / integration check results.
    endpoints_checked: list[EndpointSimulationResult] = field(default_factory=list)

    # Tests / static / syntax / build checks run.
    tests_or_checks_run: list[str] = field(default_factory=list)
    syntax_ok: bool = True
    build_ok: bool = True
    static_ok: bool = True

    # Patch size / minimality.
    changed_lines: int = 0
    is_minimal: bool = True

    # Per-finding issues discovered during simulation.
    simulation_findings: list[SimulationFinding] = field(default_factory=list)

    # Why the simulation failed (machine-readable tags).
    failure_reasons: list[str] = field(default_factory=list)

    # Actionable guidance for the patch agent to improve its next attempt.
    repair_guidance_for_patch_agent: str = ""

    # Recommended tier based on simulation evidence alone.
    # "TIER_1" | "TIER_2" | "TIER_3"
    recommended_tier: str = "TIER_2"

    # Behavior compatibility per-function results.
    behavior_checks: list[BehaviorCompatibilityResult] = field(default_factory=list)

    # Raw summary from the simulation agent for audit logs.
    raw_agent_summary: str = ""

    # Audit metadata.
    simulation_id: str = ""
    attempt_number: int = 1
    elapsed_seconds: float = 0.0
    workspace_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "confidence": round(self.confidence, 4),
            "behavior_preserved": self.behavior_preserved,
            "output_changed": self.output_changed,
            "business_logic_integrity": self.business_logic_integrity,
            "security_fixed": self.security_fixed,
            "new_risks": self.new_risks,
            "endpoints_checked": [e.to_dict() for e in self.endpoints_checked],
            "tests_or_checks_run": self.tests_or_checks_run,
            "syntax_ok": self.syntax_ok,
            "build_ok": self.build_ok,
            "static_ok": self.static_ok,
            "changed_lines": self.changed_lines,
            "is_minimal": self.is_minimal,
            "simulation_findings": [f.to_dict() for f in self.simulation_findings],
            "failure_reasons": self.failure_reasons,
            "repair_guidance_for_patch_agent": self.repair_guidance_for_patch_agent,
            "recommended_tier": self.recommended_tier,
            "behavior_checks": [b.to_dict() for b in self.behavior_checks],
            "raw_agent_summary": self.raw_agent_summary[:2000] if self.raw_agent_summary else "",
            "simulation_id": self.simulation_id,
            "attempt_number": self.attempt_number,
            "elapsed_seconds": round(self.elapsed_seconds, 2),
            "workspace_path": self.workspace_path,
        }

    @classmethod
    def fail_closed(
        cls,
        *,
        reason: str,
        attempt_number: int = 1,
        repair_guidance: str = "",
    ) -> "PatchSimulationResult":
        """Return a failed simulation result when the agent is unavailable or errors."""
        return cls(
            passed=False,
            confidence=0.0,
            behavior_preserved=False,
            output_changed=False,
            business_logic_integrity=False,
            security_fixed=False,
            failure_reasons=[reason],
            repair_guidance_for_patch_agent=repair_guidance,
            recommended_tier="TIER_3",
            raw_agent_summary=f"Simulation failed closed: {reason}",
            attempt_number=attempt_number,
        )


@dataclass
class RepairLoopAttempt:
    """Audit record for a single attempt in the repair loop."""

    attempt_number: int
    patch_diff: str
    simulation_result: PatchSimulationResult
    patch_generation_metadata: dict[str, Any] = field(default_factory=dict)
    elapsed_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "attempt_number": self.attempt_number,
            "patch_diff_lines": len(self.patch_diff.splitlines()),
            "simulation_result": self.simulation_result.to_dict(),
            "patch_generation_metadata": self.patch_generation_metadata,
            "elapsed_seconds": round(self.elapsed_seconds, 2),
        }


@dataclass
class RepairLoopResult:
    """Final output of the full repair loop across all attempts."""

    success: bool
    best_patch_diff: str
    best_simulation: PatchSimulationResult
    all_attempts: list[RepairLoopAttempt] = field(default_factory=list)

    # Recommended tier based on all evidence.
    # "TIER_1" | "TIER_2" | "TIER_3"
    recommended_tier: str = "TIER_2"

    # Why the repair loop terminated.
    # "passed_on_attempt_1" | "passed_on_attempt_2" | "max_attempts_reached" |
    # "agent_unavailable" | "patch_generation_failed"
    termination_reason: str = "max_attempts_reached"

    # Guidance for the developer (populated on Tier-3 escalation).
    developer_guidance: str = ""

    total_elapsed_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "recommended_tier": self.recommended_tier,
            "termination_reason": self.termination_reason,
            "total_elapsed_seconds": round(self.total_elapsed_seconds, 2),
            "attempts": [a.to_dict() for a in self.all_attempts],
            "best_simulation": self.best_simulation.to_dict(),
            "developer_guidance": self.developer_guidance,
        }
