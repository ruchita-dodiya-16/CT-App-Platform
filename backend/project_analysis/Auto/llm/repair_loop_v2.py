"""AutoFix repair loop v2: deterministic-first, then two-agent LLM repair.

Flow (max_cycles=2, one sim→patch feedback round per finding):

  Cycle 1:
    1. PatchAgent.generate()  → diff
    2. Deterministic: patch_safety + syntax + static validation
    3. If validation fails badly → stop (Tier 3 or retry depending on reason)
    4. SimulationAgent.verify() → SimulationVerdict
    5a. verdict=pass → return with tier1_eligible=True
    5b. verdict=doubtful and cycles < max → go to Cycle 2

  Cycle 2 (only when Cycle 1 is doubtful):
    6. PatchAgent.generate(simulation_feedback=...) → improved diff
    7. Repeat deterministic checks
    8. SimulationAgent.verify() → SimulationVerdict
    9a. verdict=pass → return with tier1_eligible=True
    9b. verdict=doubtful → return with tier1_eligible=False (Tier 2)
    9c. verdict=fail  → return with tier1_eligible=False (Tier 2 / Tier 3)

Hard limits:
- max 2 patch-generate calls per finding (max_cycles=2)
- max 2 simulation calls per finding
- Any LLM failure is caught; result falls back to tier1_eligible=False

This module produces a RepairLoopV2Result that the patch_pipeline consumes.
It never assigns Tier directly — that remains in policy/evaluator.py.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from project_analysis.Auto.llm.patch_agent import PatchAgent, PatchAgentResult
from project_analysis.Auto.llm.simulation_agent import (
    VERDICT_PASS,
    SimulationAgent,
    SimulationVerdict,
)

logger = logging.getLogger(__name__)

MAX_CYCLES = 2


@dataclass
class RepairLoopV2Result:
    """Complete output of the v2 repair loop for one finding."""

    diff: str
    success: bool

    # Agent provenance
    llm_model: str
    llm_repair_attempts: int  # 1 or 2
    patch_source: str = "llm_v2"  # for metadata/audit trail

    # Simulation outcome
    simulation_status: str = "not_run"  # "pass" | "doubtful" | "fail" | "not_run"
    simulation_confidence: float = 0.0
    simulation_risks: list[str] = field(default_factory=list)
    simulation_reasoning: str = ""

    # Tier decision hint (used by patch_pipeline to set simulation_passed)
    tier1_eligible: bool = False

    # CI risk from simulation: "low" | "medium" | "high"
    ci_risk: str = "medium"

    # Additional metadata for engine result
    patch_explanation: str = ""
    patch_confidence: float = 0.0

    failure_reason: str = ""
    parse_recovery_metadata: dict[str, Any] = field(default_factory=dict)

    # Mandatory audit fields — always populated so operators can diagnose failures.
    patch_attempted: bool = False
    llm_invoked: bool = False
    patch_attempt_count: int = 0
    simulation_attempt_count: int = 0
    repair_loop_cycles: int = 0
    empty_patch_reason: str = ""

    def to_metadata_dict(self) -> dict[str, Any]:
        return {
            "patch_source": self.patch_source,
            "llm_model": self.llm_model,
            "llm_repair_attempts": self.llm_repair_attempts,
            "simulation_status": self.simulation_status,
            "simulation_confidence": self.simulation_confidence,
            "simulation_risks": list(self.simulation_risks),
            "simulation_reasoning": self.simulation_reasoning,
            "tier1_eligible": self.tier1_eligible,
            "ci_risk": self.ci_risk,
            "generated_by": "llm",
            "repair_loop_version": "v2",
            "parse_recovery": dict(self.parse_recovery_metadata),
            # Audit fields.
            "patch_attempted": self.patch_attempted,
            "llm_invoked": self.llm_invoked,
            "patch_attempt_count": self.patch_attempt_count,
            "simulation_attempt_count": self.simulation_attempt_count,
            "repair_loop_cycles": self.repair_loop_cycles,
            "final_failure_reason": self.failure_reason,
            "empty_patch_reason": self.empty_patch_reason,
        }

    def as_patch_simulation_result(self) -> Any:
        """Convert to PatchSimulationResult for compatibility with existing tiering."""
        try:
            from project_analysis.Auto.llm.simulation import PatchSimulationResult

            result = PatchSimulationResult()
            result.patch_applied = self.success and bool(self.diff.strip())
            result.syntax_passed = self.success
            result.static_validation_passed = self.success
            result.semantic_validation_passed = True
            result.behavior_regression_detected = not self.tier1_eligible and self.simulation_status == "fail"
            result.new_security_issue_detected = False
            result.simulation_complete = self.tier1_eligible
            if self.diff:
                result.changed_lines = sum(
                    1
                    for ln in self.diff.splitlines()
                    if ln.startswith(("+", "-")) and not ln.startswith(("+++", "---"))
                )
            if self.simulation_risks:
                result.risky_changes = list(self.simulation_risks)
            return result
        except Exception as exc:
            logger.debug("RepairLoopV2Result.as_patch_simulation_result failed: %s", exc)
            return None


def run_repair_loop_v2(
    *,
    finding: dict[str, Any],
    source_code: str,
    source_file: Path | None,
    language: str,
    gateway: Any,  # LLMGateway
    fix_intent: Any | None = None,
    validate_fn: Any | None = None,
    max_cycles: int = MAX_CYCLES,
    codemod_hint: dict[str, Any] | None = None,
    brain_context: dict[str, Any] | None = None,
    llm_deadline: float | None = None,
) -> RepairLoopV2Result:
    """Run the two-agent repair loop for one finding.

    Parameters
    ----------
    finding:
        Security finding dict.
    source_code:
        Full original source file content.
    source_file:
        Path to the source file.
    language:
        Source language.
    gateway:
        LLMGateway — both PatchAgent and SimulationAgent use the same
        gateway (different prompts / purpose keys, same scripted queue in tests).
    fix_intent:
        Optional FixIntent from the engine.
    validate_fn:
        Optional deterministic validation callback used for cheap syntax/static
        checks between patch generation and LLM simulation.
    max_cycles:
        Hard cap on patch-generate + simulate cycles (default 2).
    """
    patch_agent = PatchAgent()
    sim_agent = SimulationAgent()

    source_path_str = source_file.as_posix() if source_file else ""
    finding_id = str(finding.get("id") or finding.get("finding_id") or "unknown")
    last_sim: SimulationVerdict | None = None
    last_patch: PatchAgentResult | None = None
    last_patch_feedback: str | None = None
    attempts = 0
    sim_attempts = 0
    cycles_completed = 0
    parse_recovery_meta: dict[str, Any] = {}
    patch_attempt_log: list[dict[str, Any]] = []

    for cycle in range(1, max_cycles + 1):
        patch_feedback: str | None = None
        if last_patch_feedback:
            patch_feedback = last_patch_feedback
            logger.info(
                "repair_loop_v2: cycle=%d finding=%s retrying with deterministic patch feedback",
                cycle,
                finding_id,
            )
        elif last_sim is not None and last_sim.is_doubtful:
            patch_feedback = last_sim.feedback_for_patch_agent()
            logger.info(
                "repair_loop_v2: cycle=%d finding=%s retrying with sim feedback",
                cycle,
                finding_id,
            )

        # --- Step 1: Patch generation ---
        logger.info(
            "repair_loop_v2: cycle=%d finding=%s calling PatchAgent",
            cycle,
            finding_id,
        )
        patch = patch_agent.generate(
            finding=finding,
            source_code=source_code,
            source_file=source_file,
            language=language,
            fix_intent=fix_intent,
            gateway=gateway,
            simulation_feedback=patch_feedback,
            attempt_number=cycle,
            max_attempts=max_cycles,
            codemod_hint=codemod_hint,
            brain_context=brain_context,
            llm_deadline=llm_deadline,
        )
        attempts += 1
        last_patch = patch
        if patch.parse_metadata:
            parse_recovery_meta = {**parse_recovery_meta, **patch.parse_metadata}
        patch_attempt_log.append(
            {
                "cycle": cycle,
                "success": patch.success,
                "failure_reason": patch.failure_reason,
                "parse_metadata": dict(patch.parse_metadata),
            }
        )

        if (not patch.success or not patch.diff.strip()) and patch.failure_reason == "invalid_json":
            logger.info(
                "repair_loop_v2: cycle=%d finding=%s invalid_json — compact retry",
                cycle,
                finding_id,
            )
            retry = patch_agent.generate(
                finding=finding,
                source_code=source_code,
                source_file=source_file,
                language=language,
                fix_intent=fix_intent,
                gateway=gateway,
                simulation_feedback=patch_feedback,
                attempt_number=cycle,
                max_attempts=max_cycles,
                codemod_hint=codemod_hint,
                brain_context=brain_context,
                compact_mode=True,
                llm_deadline=llm_deadline,
            )
            attempts += 1
            last_patch = retry
            if retry.parse_metadata:
                parse_recovery_meta = {**parse_recovery_meta, **retry.parse_metadata}
            patch_attempt_log.append(
                {
                    "cycle": cycle,
                    "retry": "compact_json",
                    "success": retry.success,
                    "failure_reason": retry.failure_reason,
                    "parse_metadata": dict(retry.parse_metadata),
                }
            )

        patch = last_patch
        if patch is None or not patch.success or not patch.diff.strip():
            logger.info(
                "repair_loop_v2: cycle=%d finding=%s patch agent returned no diff (%s)",
                cycle,
                finding_id,
                (patch.failure_reason if patch else "no_patch"),
            )
            if cycle >= max_cycles:
                break
            continue

        # --- Step 2: Deterministic validation (cheap guard before LLM sim) ---
        det_checks: dict[str, Any] = {}
        if not _passes_deterministic_guard(
            diff=patch.diff,
            source_code=source_code,
            language=language,
            validate_fn=validate_fn,
            finding=finding,
            det_checks_out=det_checks,
            source_file=source_file,
        ):
            failure = str(det_checks.get("failure") or "deterministic_guard_failed")
            logger.info(
                "repair_loop_v2: cycle=%d finding=%s deterministic guard failed: %s",
                cycle,
                finding_id,
                failure,
            )
            last_patch_feedback = _build_structured_repair_feedback(
                det_checks,
                previous_patch=patch.diff,
            )
            last_sim = None
            if cycle >= max_cycles:
                syntax_failed = (
                    det_checks.get("syntax") == "fail" or det_checks.get("syntax_failed") is True
                )
                if syntax_failed or failure in {"diff_does_not_apply", "invalid_diff_format", "patch_safety_failed"}:
                    return _result_failed(patch, attempts, f"{failure}_after_cycles")
                return _result_tier2_candidate(patch, attempts, f"{failure}_after_cycles", det_checks)
            continue

        last_patch_feedback = None

        # --- Step 3: LLM simulation (independent verification) ---
        logger.info(
            "repair_loop_v2: cycle=%d finding=%s calling SimulationAgent",
            cycle,
            finding_id,
        )
        sim_verdict = sim_agent.verify(
            finding=finding,
            original_code=source_code,
            diff=patch.diff,
            language=language,
            gateway=gateway,
            deterministic_checks=det_checks or None,
            source_path=source_path_str,
            llm_deadline=llm_deadline,
        )
        sim_attempts += 1
        last_sim = sim_verdict
        cycles_completed = cycle

        logger.info(
            "repair_loop_v2: cycle=%d finding=%s sim verdict=%s confidence=%.2f tier1_safe=%s",
            cycle,
            finding_id,
            sim_verdict.verdict,
            sim_verdict.confidence,
            sim_verdict.tier1_safe,
        )

        if sim_verdict.simulation_passed:
            return RepairLoopV2Result(
                diff=patch.diff,
                success=True,
                llm_model=patch.model or sim_verdict.model or "",
                llm_repair_attempts=attempts,
                simulation_status=VERDICT_PASS,
                simulation_confidence=sim_verdict.confidence,
                simulation_risks=sim_verdict.risks,
                simulation_reasoning=sim_verdict.reasoning,
                tier1_eligible=True,
                ci_risk=sim_verdict.ci_risk,
                patch_explanation=patch.explanation,
                patch_confidence=patch.confidence,
                parse_recovery_metadata={
                    **parse_recovery_meta,
                    "patch_attempts": patch_attempt_log,
                    "simulation_audit": sim_verdict.audit_metadata,
                },
                patch_attempted=True,
                llm_invoked=True,
                patch_attempt_count=attempts,
                simulation_attempt_count=sim_attempts,
                repair_loop_cycles=cycles_completed,
            )

        if sim_verdict.recommended_tier == "TIER_2" and sim_verdict.parse_error:
            return RepairLoopV2Result(
                diff=patch.diff,
                success=True,
                llm_model=patch.model or sim_verdict.model or "",
                llm_repair_attempts=attempts,
                simulation_status="doubtful",
                simulation_confidence=sim_verdict.confidence,
                simulation_risks=sim_verdict.risks,
                simulation_reasoning=sim_verdict.reasoning,
                tier1_eligible=False,
                ci_risk=sim_verdict.ci_risk,
                patch_explanation=patch.explanation,
                patch_confidence=patch.confidence,
                failure_reason=sim_verdict.failure_reason or "simulation_invalid_json_tier2",
                parse_recovery_metadata={
                    **parse_recovery_meta,
                    "patch_attempts": patch_attempt_log,
                    "simulation_audit": sim_verdict.audit_metadata,
                },
                patch_attempted=True,
                llm_invoked=True,
                patch_attempt_count=attempts,
                simulation_attempt_count=sim_attempts,
                repair_loop_cycles=cycles_completed,
            )

        if sim_verdict.is_fail:
            # Definite failure — stop cycling.
            logger.info(
                "repair_loop_v2: cycle=%d finding=%s sim fail — stopping",
                cycle,
                finding_id,
            )
            break

        # verdict is DOUBTFUL and we still have cycles left — loop continues.
        if cycle >= max_cycles:
            # Exhausted cycles on doubtful — Tier 2.
            break

    # --- Loop exhausted or patch agent returned nothing ---
    if last_patch is not None and last_patch.success and last_sim is not None:
        sim_status = last_sim.verdict if not last_sim.parse_error else "fail"
        if last_sim.recommended_tier == "TIER_2":
            sim_status = "doubtful"
        return RepairLoopV2Result(
            diff=last_patch.diff,
            success=True,
            llm_model=last_patch.model or last_sim.model or "",
            llm_repair_attempts=attempts,
            simulation_status=sim_status,
            simulation_confidence=last_sim.confidence,
            simulation_risks=last_sim.risks,
            simulation_reasoning=last_sim.reasoning,
            tier1_eligible=False,
            ci_risk=last_sim.ci_risk,
            patch_explanation=last_patch.explanation,
            patch_confidence=last_patch.confidence,
            parse_recovery_metadata={
                **parse_recovery_meta,
                "patch_attempts": patch_attempt_log,
                "simulation_audit": last_sim.audit_metadata,
            },
            patch_attempted=True,
            llm_invoked=True,
            patch_attempt_count=attempts,
            simulation_attempt_count=sim_attempts,
            repair_loop_cycles=cycles_completed,
        )

    failure_reason = last_patch.failure_reason if last_patch else "no_patch_generated"
    # empty_patch_reason is only set after real attempt(s) failed.
    empty_patch_reason = failure_reason if attempts > 0 else ""
    return RepairLoopV2Result(
        diff="",
        success=False,
        llm_model=last_patch.model if last_patch else "",
        llm_repair_attempts=attempts,
        simulation_status="not_run",
        tier1_eligible=False,
        failure_reason=failure_reason,
        empty_patch_reason=empty_patch_reason,
        parse_recovery_metadata={
            **parse_recovery_meta,
            "patch_attempts": patch_attempt_log,
        },
        patch_attempted=(attempts > 0),
        llm_invoked=(attempts > 0),
        patch_attempt_count=attempts,
        simulation_attempt_count=sim_attempts,
        repair_loop_cycles=cycles_completed,
    )


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def _build_structured_repair_feedback(
    det_checks: dict[str, Any],
    *,
    previous_patch: str = "",
) -> str:
    """Build JSON repair feedback for PatchAgent retries."""
    import json

    failure = str(det_checks.get("failure") or "deterministic_guard_failed")
    gate_map = {
        "syntax_check_failed": "syntax",
        "static_validation_failed": "static",
        "semantic_validation_failed": "semantic",
        "exploit_replay_failed": "exploit_replay",
        "patch_safety_failed": "static",
        "diff_does_not_apply": "syntax",
    }
    failed_gate = gate_map.get(failure, failure.replace("_failed", "").replace("_check", ""))
    if failed_gate not in {"syntax", "static", "semantic", "exploit_replay", "simulation"}:
        if det_checks.get("syntax_failed"):
            failed_gate = "syntax"
        elif det_checks.get("static") == "fail":
            failed_gate = "static"
        elif det_checks.get("semantic") == "fail":
            failed_gate = "semantic"
        else:
            failed_gate = "syntax"

    payload = {
        "failed_gate": failed_gate,
        "error_summary": _det_failure_feedback(det_checks),
        "file": det_checks.get("file") or "",
        "line": det_checks.get("line") or "",
        "validator_output": det_checks.get("validator_output") or det_checks.get("validate_fn_error") or "",
        "previous_patch": previous_patch[:4000] if previous_patch else "",
        "instruction": (
            "Generate a corrected minimal patch. Preserve behavior. "
            "Do not rewrite unrelated code. Insert imports after module docstring "
            "and future imports. Preserve original call structure unless changing "
            "the vulnerable sink."
        ),
    }
    return json.dumps(payload, indent=2)


def _det_failure_feedback(det_checks: dict[str, Any]) -> str:
    """Build PatchAgent retry feedback from deterministic guard failures."""
    failure = str(det_checks.get("failure") or "")
    if failure == "path_traversal_detected":
        return (
            "Deterministic check FAILED: path traversal detected in diff. "
            "All file paths must be relative (no '..' components, no absolute paths). "
            "Use repo-relative paths matching repository_context.repo_relative_path."
        )
    if failure == "binary_file_in_diff":
        return (
            "Deterministic check FAILED: binary files are not allowed in the diff. "
            "Only modify text source files."
        )
    if failure == "invalid_diff_format":
        return (
            "Deterministic check FAILED: diff format is invalid. "
            "Return a valid unified diff with --- a/path and +++ b/path headers for each file, "
            "followed by @@ hunk headers. Prefer diff_encoding=base64 with unified_diff_b64."
        )
    if failure == "diff_does_not_apply":
        return (
            "Deterministic check FAILED: unified_diff does not apply to the source file. "
            "Regenerate the diff using EXACT line numbers from code_context and copy every "
            "context line verbatim (quotes, spacing, indentation). "
            "Diff headers must use the repo_relative_path from repository_context."
        )
    if failure == "patch_safety_failed":
        reasons = det_checks.get("patch_safety_reasons") or []
        return (
            "Deterministic check FAILED: patch safety rejected this diff. "
            f"Reasons: {reasons}. Produce a smaller, safer patch."
        )
    if det_checks.get("syntax_failed"):
        return (
            "Deterministic check FAILED: patched code has syntax errors. "
            "Fix syntax while preserving the security remediation. "
            "Insert imports after the module docstring and any __future__ imports."
        )
    if failure == "static_validation_failed":
        return (
            "Deterministic check FAILED: static validation rejected this patch. "
            "Preserve original call structure; do not remove required lines such as urlopen(...)."
        )
    if failure == "semantic_validation_failed":
        return (
            "Deterministic check FAILED: semantic validation failed. "
            "Ensure the fix addresses the vulnerability without breaking behavior."
        )
    return f"Deterministic check FAILED ({failure}). Regenerate a minimal valid unified diff."


def _passes_deterministic_guard(
    *,
    diff: str,
    source_code: str,
    language: str,
    validate_fn: Any | None,
    finding: dict[str, Any],
    det_checks_out: dict[str, Any],
    source_file: Path | None = None,
) -> bool:
    """Run cheap deterministic checks before calling LLM simulation.

    Supports multi-file diffs: validates overall diff structure, path traversal,
    file/line count limits, then attempts to apply the primary file hunk.
    Populates `det_checks_out` in-place with results so they can be forwarded
    to the simulation agent as context.  Returns True when all hard guards pass.
    """
    from project_analysis.Auto.diff_utils import (
        apply_unified_diff,
        check_path_traversal,
        count_diff_changed_lines,
        count_diff_files,
        validate_multi_file_diff,
    )
    from project_analysis.Auto.policy.defaults import max_tier1_changed_lines, max_tier1_files

    # 0. Multi-file diff structural validation
    is_valid, failures = validate_multi_file_diff(
        diff,
        max_changed_lines=max_tier1_changed_lines() * 2,  # hard outer limit (2× policy)
        max_files=max_tier1_files() * 2,
    )
    if not is_valid:
        det_checks_out["diff_validation"] = "failed"
        det_checks_out["diff_validation_failures"] = failures
        # Path traversal is a hard stop
        if any("path_traversal" in f for f in failures):
            det_checks_out["failure"] = "path_traversal_detected"
            return False
        # Binary file is a hard stop
        if any("binary_file" in f for f in failures):
            det_checks_out["failure"] = "binary_file_in_diff"
            return False
        # Empty/malformed diff — don't apply
        if (
            "empty_diff" in failures
            or "missing_diff_headers" in failures
            or "missing_diff_hunks" in failures
            or "malformed_hunk_header" in failures
        ):
            det_checks_out["failure"] = "invalid_diff_format"
            det_checks_out["diff_apply"] = "failed"
            return False
    else:
        det_checks_out["diff_validation"] = "passed"

    # 1. Try to apply the diff to the primary source file
    modified = apply_unified_diff(source_code, diff)
    if modified is None:
        det_checks_out["diff_apply"] = "failed"
        det_checks_out["failure"] = "diff_does_not_apply"
        return False
    det_checks_out["diff_apply"] = "passed"

    # 2. Patch safety check
    try:
        from project_analysis.Auto.validators.patch_safety import run_patch_safety_validation

        safety_ok = run_patch_safety_validation(diff=diff, finding=finding)
        det_checks_out["patch_safety"] = "pass" if safety_ok else "fail"
        if not safety_ok:
            det_checks_out["patch_safety_reasons"] = ["patch_safety_validation_failed"]
            det_checks_out["failure"] = "patch_safety_failed"
            return False
    except ImportError:
        det_checks_out["patch_safety"] = "skipped"

    # 3. Syntax check
    try:
        from project_analysis.Auto.validators.syntax import run_syntax_validation

        syntax_ok = run_syntax_validation(language, modified)
        det_checks_out["syntax"] = "pass" if syntax_ok else "fail"
        if not syntax_ok:
            det_checks_out["syntax_failed"] = True
            det_checks_out["failure"] = "syntax_check_failed"
            return False
    except ImportError:
        det_checks_out["syntax"] = "skipped"

    # 4. Structural (static/semantic) validation via validate_fn when available
    if validate_fn is not None:
        try:
            modified_code = apply_unified_diff(source_code, diff) or source_code
            val_result, _ev = validate_fn(language, source_code, modified_code, diff, finding)
            det_checks_out["static"] = getattr(val_result, "static", "unknown")
            det_checks_out["semantic"] = getattr(val_result, "semantic", "unknown")
            det_checks_out["validation_results"] = val_result
            det_checks_out["validator_output"] = (
                f"syntax={getattr(val_result, 'syntax', '?')} "
                f"static={getattr(val_result, 'static', '?')} "
                f"semantic={getattr(val_result, 'semantic', '?')}"
            )
            if getattr(val_result, "static", "pass") != "pass":
                det_checks_out["failure"] = "static_validation_failed"
                return False
            if getattr(val_result, "semantic", "pass") != "pass":
                det_checks_out["failure"] = "semantic_validation_failed"
                return False
        except Exception as exc:
            det_checks_out["validate_fn_error"] = str(exc)[:120]

    return True


def _result_tier2_candidate(
    patch: PatchAgentResult,
    attempts: int,
    reason: str,
    det_checks: dict[str, Any],
) -> RepairLoopV2Result:
    """Patch applies with syntax OK but validators uncertain — Tier-2 candidate."""
    return RepairLoopV2Result(
        diff=patch.diff if patch else "",
        success=True,
        llm_model=patch.model if patch else "",
        llm_repair_attempts=attempts,
        simulation_status="not_run",
        tier1_eligible=False,
        patch_explanation=patch.explanation if patch else "",
        patch_confidence=patch.confidence if patch else 0.0,
        failure_reason=reason,
        parse_recovery_metadata={"deterministic_checks": det_checks},
        patch_attempted=(attempts > 0),
        llm_invoked=(attempts > 0),
        patch_attempt_count=attempts,
    )


def _result_failed(
    patch: PatchAgentResult,
    attempts: int,
    reason: str,
) -> RepairLoopV2Result:
    return RepairLoopV2Result(
        diff=patch.diff if patch else "",
        success=False,
        llm_model=patch.model if patch else "",
        llm_repair_attempts=attempts,
        simulation_status="not_run",
        tier1_eligible=False,
        patch_explanation=patch.explanation if patch else "",
        patch_confidence=patch.confidence if patch else 0.0,
        failure_reason=reason,
        empty_patch_reason=reason if not (patch and patch.diff.strip()) else "",
        patch_attempted=(attempts > 0),
        llm_invoked=(attempts > 0),
        patch_attempt_count=attempts,
    )
