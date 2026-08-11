"""AutoFix Patch-Generation → Simulation → Repair Loop.

Implements the iterative repair loop:
  Attempt 1: Generate patch → apply to temp workspace → simulate
              If pass  → return (Tier-1 eligible result)
              If fail  → collect simulation feedback

  Attempt 2: Send simulation feedback to patch agent → generate improved patch
              → apply to fresh temp workspace → simulate
              If pass  → return (Tier-1 or Tier-2 depending on confidence)
              If fail  → classify failure

  After all attempts fail:
    - If any attempt had behavior-preserving but policy-exceeding patch → Tier-2
    - Otherwise (behavior-breaking or unknown) → Tier-3

The loop never modifies the real working tree.  All patches are applied to a
temporary copy under ``tempfile.mkdtemp()``.

Architecture notes:
  - Uses the existing ``PatchAgent`` and ``SimulationAgent`` via ``LLMGateway``.
  - Uses ``project_analysis.Auto.llm.gateway`` — never imports provider SDKs.
  - Produces structured ``RepairLoopResult`` with full audit trail.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from project_analysis.Auto.simulation.models import (
    PatchSimulationRequest,
    PatchSimulationResult,
    RepairLoopAttempt,
    RepairLoopResult,
    SimulationFinding,
)

logger = logging.getLogger(__name__)


def run_repair_loop(
    *,
    finding: dict[str, Any],
    source_file: Path,
    language: str,
    file_content: str,
    fix_intent: str,
    gateway: Any,
    max_attempts: int = 2,
) -> RepairLoopResult:
    """Run the patch-generate → simulate → repair loop.

    Parameters
    ----------
    finding:
        Validated finding dict (finding_id, title, threat_description,
        threat_type, exploit_type, control_point, line_number, fix_hint).
    source_file:
        Path to the real source file (never modified — only read).
    language:
        Programming language of the source file (e.g. "python", "javascript").
    file_content:
        Current content of the source file.
    fix_intent:
        Human-readable fix intent string.
    gateway:
        ``LLMGateway`` instance used to call the LLM.  Must implement the
        ``LLMGateway`` interface from ``project_analysis.Auto.llm.gateway``.
    max_attempts:
        Maximum patch-generate → simulate cycles.  Default 2.  Must be ≥ 1.

    Returns
    -------
    RepairLoopResult
        Structured result with best patch, simulation results, recommended tier,
        and full per-attempt audit trail.
    """
    finding_id = str(finding.get("finding_id") or finding.get("id") or "unknown")
    max_attempts = max(1, int(max_attempts))

    from project_analysis.Auto.llm.patch_agent import PatchAgent
    from project_analysis.Auto.llm.simulation_agent import SimulationAgent

    patch_agent = PatchAgent()
    sim_agent = SimulationAgent()

    all_attempts: list[RepairLoopAttempt] = []
    best_patch_diff = ""
    best_simulation: PatchSimulationResult | None = None
    prior_feedback = ""
    loop_start = time.monotonic()

    for attempt_num in range(1, max_attempts + 1):
        attempt_start = time.monotonic()
        logger.info(
            "repair_loop: finding=%s attempt=%d/%d",
            finding_id,
            attempt_num,
            max_attempts,
        )

        # ── Step 1: Generate patch ────────────────────────────────────────
        patch_result = _generate_patch(
            patch_agent=patch_agent,
            finding=finding,
            file_content=file_content,
            language=language,
            fix_intent=fix_intent,
            prior_feedback=prior_feedback,
            attempt_num=attempt_num,
            finding_id=finding_id,
            source_file=source_file,
            gateway=gateway,
        )

        if not patch_result["success"]:
            reason = str(patch_result.get("reason", ""))
            sim_result = PatchSimulationResult.fail_closed(
                reason=f"patch_generation_failed: {reason}",
                attempt_number=attempt_num,
            )
            all_attempts.append(
                RepairLoopAttempt(
                    attempt_number=attempt_num,
                    patch_diff=patch_result.get("diff", ""),
                    simulation_result=sim_result,
                    patch_generation_metadata=patch_result,
                    elapsed_seconds=time.monotonic() - attempt_start,
                )
            )
            if best_simulation is None:
                best_simulation = sim_result
            # Retry once on invalid_json after compact JSON repair pass.
            if reason == "invalid_json" and attempt_num < max_attempts:
                logger.info(
                    "repair_loop: finding=%s invalid_json on attempt %d — retrying",
                    finding_id,
                    attempt_num,
                )
                prior_feedback = (
                    "Previous response was invalid JSON. Return ONLY valid JSON. "
                    "Prefer diff_encoding=base64 with unified_diff_b64 or diff_lines array."
                )
                continue
            if attempt_num >= max_attempts:
                break
            continue

        patch_diff = patch_result["diff"]
        best_patch_diff = patch_diff

        # ── Step 2: Apply to isolated temp workspace ───────────────────────
        workspace_dir = tempfile.mkdtemp(prefix=f"autofix_sim_{finding_id[:12]}_")
        try:
            workspace_file = _copy_to_workspace(
                workspace_dir=workspace_dir,
                source_file=source_file,
                patched_code=patch_result.get("patched_code", ""),
                original_code=file_content,
                patch_diff=patch_diff,
            )

            if workspace_file is None:
                sim_result = PatchSimulationResult.fail_closed(
                    reason="workspace_apply_failed",
                    attempt_number=attempt_num,
                )
                all_attempts.append(
                    RepairLoopAttempt(
                        attempt_number=attempt_num,
                        patch_diff=patch_diff,
                        simulation_result=sim_result,
                        patch_generation_metadata=patch_result,
                        elapsed_seconds=time.monotonic() - attempt_start,
                    )
                )
                if best_simulation is None:
                    best_simulation = sim_result
                continue

            # ── Step 3: Simulate ─────────────────────────────────────────
            sim_request = PatchSimulationRequest(
                finding_id=finding_id,
                source_file=source_file.as_posix(),
                language=language,
                original_code=file_content,
                patched_code=workspace_file.read_text(encoding="utf-8", errors="replace"),
                patch_diff=patch_diff,
                fix_intent=fix_intent,
                threat_type=str(finding.get("threat_type", "")),
                exploit_type=str(finding.get("exploit_type", "")),
                control_point=str(finding.get("control_point", "")),
                workspace_root=workspace_dir,
                attempt_number=attempt_num,
                max_attempts=max_attempts,
                prior_simulation_feedback=prior_feedback,
            )

            sim_verdict = _run_simulation(sim_agent=sim_agent, request=sim_request, gateway=gateway)
            sim_result = _verdict_to_result(sim_verdict, sim_request)

            if best_simulation is None or sim_result.confidence > best_simulation.confidence:
                best_simulation = sim_result
                best_patch_diff = patch_diff

        finally:
            try:
                shutil.rmtree(workspace_dir, ignore_errors=True)
            except Exception:
                pass

        attempt = RepairLoopAttempt(
            attempt_number=attempt_num,
            patch_diff=patch_diff,
            simulation_result=sim_result,
            patch_generation_metadata=patch_result,
            elapsed_seconds=time.monotonic() - attempt_start,
        )
        all_attempts.append(attempt)

        if sim_result.passed:
            logger.info(
                "repair_loop: finding=%s PASSED on attempt %d (confidence=%.2f)",
                finding_id,
                attempt_num,
                sim_result.confidence,
            )
            return RepairLoopResult(
                success=True,
                best_patch_diff=best_patch_diff,
                best_simulation=sim_result,
                all_attempts=all_attempts,
                recommended_tier=sim_result.recommended_tier or "TIER_1",
                termination_reason=f"passed_on_attempt_{attempt_num}",
                total_elapsed_seconds=time.monotonic() - loop_start,
            )

        # Collect feedback for next attempt.
        prior_feedback = _build_repair_feedback(sim_result, attempt_num)
        logger.info(
            "repair_loop: finding=%s attempt %d FAILED (confidence=%.2f). Reasons: %s",
            finding_id,
            attempt_num,
            sim_result.confidence,
            sim_result.failure_reasons,
        )

    # All attempts exhausted — classify failure.
    total_elapsed = time.monotonic() - loop_start
    final_sim = best_simulation or PatchSimulationResult.fail_closed(
        reason="no_successful_simulation",
        attempt_number=max_attempts,
    )

    recommended_tier, termination_reason = _classify_failure(all_attempts, final_sim)

    developer_guidance = ""
    if recommended_tier == "TIER_3":
        developer_guidance = (
            f"AutoFix could not generate a safe patch for finding {finding_id!r} "
            f"after {max_attempts} attempt(s). "
            f"Failure reasons from last simulation: {', '.join(final_sim.failure_reasons)}. "
            "Use MCP tools to inspect the repository context and implement a manual fix. "
            f"Repair guidance from simulation agent: {final_sim.repair_guidance_for_patch_agent}"
        )

    logger.warning(
        "repair_loop: finding=%s ALL ATTEMPTS FAILED → %s (%s)",
        finding_id,
        recommended_tier,
        termination_reason,
    )

    return RepairLoopResult(
        success=False,
        best_patch_diff=best_patch_diff,
        best_simulation=final_sim,
        all_attempts=all_attempts,
        recommended_tier=recommended_tier,
        termination_reason=termination_reason,
        developer_guidance=developer_guidance,
        total_elapsed_seconds=total_elapsed,
    )


# ── Internal helpers ──────────────────────────────────────────────────────────


def _generate_patch(
    *,
    patch_agent: Any,
    finding: dict[str, Any],
    file_content: str,
    language: str,
    fix_intent: str,
    prior_feedback: str,
    attempt_num: int,
    finding_id: str,
    source_file: Path | None = None,
    gateway: Any = None,
) -> dict[str, Any]:
    """Call PatchAgent.generate and return a normalized result dict."""
    try:
        compact = bool(prior_feedback and "invalid JSON" in prior_feedback)
        result = patch_agent.generate(
            finding=finding,
            source_code=file_content,
            source_file=source_file,
            language=language,
            fix_intent=fix_intent,
            gateway=gateway,
            simulation_feedback=prior_feedback or None,
            attempt_number=attempt_num,
            compact_mode=compact,
        )
        if not result.success or not result.diff.strip():
            return {
                "success": False,
                "diff": "",
                "patched_code": "",
                "reason": result.failure_reason or "empty_diff",
                "parse_metadata": dict(result.parse_metadata),
                "model": result.model,
                "provider": result.provider,
                "patch_source": "llm",
                "attempt": attempt_num,
            }
        # Apply the diff to the original content to get the patched code.
        patched = _apply_diff_to_content(file_content, result.diff)
        if patched is None:
            return {
                "success": False,
                "diff": result.diff,
                "patched_code": "",
                "reason": "diff_does_not_apply",
                "parse_metadata": dict(result.parse_metadata),
                "model": result.model,
                "provider": result.provider,
                "patch_source": "llm",
                "attempt": attempt_num,
            }
        return {
            "success": True,
            "diff": result.diff,
            "patched_code": patched,
            "confidence": result.confidence,
            "explanation": result.explanation,
            "files_touched": result.files_touched,
            "risk_notes": result.risk_notes,
            "model": result.model,
            "provider": result.provider,
            "parse_metadata": dict(result.parse_metadata),
            "patch_source": "llm",
            "attempt": attempt_num,
        }
    except Exception as exc:
        logger.warning("repair_loop: PatchAgent.generate failed for %s: %s", finding_id, exc)
        return {
            "success": False,
            "diff": "",
            "patched_code": "",
            "reason": f"patch_agent_exception: {type(exc).__name__}: {str(exc)[:200]}",
            "patch_source": "llm",
            "attempt": attempt_num,
        }


def _apply_diff_to_content(original: str, diff: str) -> str | None:
    """Apply a unified diff to original content.  Returns None on failure."""
    if not (diff or "").strip():
        return original
    try:
        from project_analysis.Auto.diff_utils import apply_unified_diff

        result = apply_unified_diff(original, diff)
        return result
    except Exception:
        return None


def _copy_to_workspace(
    *,
    workspace_dir: str,
    source_file: Path,
    patched_code: str,
    original_code: str,
    patch_diff: str,
) -> Path | None:
    """Write the patched file to the isolated workspace.  Returns None on failure."""
    try:
        workspace_path = Path(workspace_dir) / source_file.name
        code = patched_code if patched_code.strip() else original_code
        workspace_path.write_text(code, encoding="utf-8")
        return workspace_path
    except Exception as exc:
        logger.warning("repair_loop: workspace write failed: %s", exc)
        return None


def _run_simulation(*, sim_agent: Any, request: PatchSimulationRequest, gateway: Any) -> Any:
    """Call SimulationAgent.verify with the request.  Returns SimulationVerdict."""
    try:
        finding_dict = {
            "finding_id": request.finding_id,
            "threat_type": request.threat_type,
            "exploit_type": request.exploit_type,
            "control_point": request.control_point,
        }
        if request.prior_simulation_feedback:
            finding_dict["simulation_feedback"] = request.prior_simulation_feedback

        verdict = sim_agent.verify(
            finding=finding_dict,
            original_code=request.original_code,
            diff=request.patch_diff,
            language=request.language,
            gateway=gateway,
            source_path=request.source_file,
        )
        return verdict
    except Exception as exc:
        logger.warning(
            "repair_loop: SimulationAgent.verify failed for %s: %s",
            request.finding_id,
            exc,
        )
        return None


def _verdict_to_result(verdict: Any, request: PatchSimulationRequest) -> PatchSimulationResult:
    """Convert a SimulationVerdict into a PatchSimulationResult."""
    if verdict is None:
        return PatchSimulationResult.fail_closed(
            reason="simulation_agent_unavailable",
            attempt_number=request.attempt_number,
        )

    # Map SimulationVerdict (existing model) → PatchSimulationResult (new model).
    passed = getattr(verdict, "verdict", "fail") == "pass" and getattr(verdict, "tier1_safe", False)
    confidence = float(getattr(verdict, "confidence", 0.0))
    behavior_preserved = getattr(verdict, "behavior_preserved", False)
    security_fixed = getattr(verdict, "security_improved", False)
    may_break_code = getattr(verdict, "may_break_code", True)
    risks = list(getattr(verdict, "risks", []))
    reasoning = str(getattr(verdict, "reasoning", ""))
    parse_error = getattr(verdict, "parse_error", False)
    failure_reason = getattr(verdict, "failure_reason", "")

    if parse_error:
        return PatchSimulationResult.fail_closed(
            reason=f"simulation_parse_error: {failure_reason}",
            attempt_number=request.attempt_number,
        )

    failure_reasons: list[str] = []
    if not passed:
        if may_break_code:
            failure_reasons.append("may_break_code")
        if not security_fixed:
            failure_reasons.append("security_not_fixed")
        if not behavior_preserved:
            failure_reasons.append("behavior_not_preserved")
        failure_reasons.extend(risks)
        if not failure_reasons:
            failure_reasons.append("simulation_verdict_not_pass")

    verdict_str = getattr(verdict, "verdict", "fail")
    if passed:
        recommended_tier = "TIER_1"
    elif verdict_str == "doubtful":
        recommended_tier = "TIER_2"
    else:
        recommended_tier = "TIER_3" if may_break_code else "TIER_2"

    repair_guidance = ""
    if not passed:
        parts = []
        if not security_fixed:
            parts.append("The patch does not fix the reported vulnerability.")
        if may_break_code:
            parts.append("The patch may break existing code or behavior.")
        if not behavior_preserved:
            parts.append("The patch changes observable behavior.")
        if risks:
            parts.append(f"New risks introduced: {', '.join(risks)}.")
        parts.append(f"Simulation reasoning: {reasoning}")
        repair_guidance = " ".join(parts)

    findings: list[SimulationFinding] = []
    for risk in risks:
        findings.append(
            SimulationFinding(
                severity="high",
                category="new_risk",
                description=str(risk),
            )
        )

    return PatchSimulationResult(
        passed=passed,
        confidence=confidence,
        behavior_preserved=behavior_preserved,
        output_changed=not behavior_preserved,
        business_logic_integrity=behavior_preserved,
        security_fixed=security_fixed,
        new_risks=risks,
        simulation_findings=findings,
        failure_reasons=failure_reasons,
        repair_guidance_for_patch_agent=repair_guidance,
        recommended_tier=recommended_tier,
        raw_agent_summary=reasoning,
        simulation_id=str(uuid.uuid4())[:8],
        attempt_number=request.attempt_number,
    )


def _build_repair_feedback(sim_result: PatchSimulationResult, attempt_num: int) -> str:
    """Build feedback string to pass to the patch agent on the next attempt."""
    lines = [
        f"Attempt {attempt_num} simulation failed.",
        "",
        "Issues found:",
    ]
    if sim_result.failure_reasons:
        for reason in sim_result.failure_reasons:
            lines.append(f"  - {reason}")
    if sim_result.repair_guidance_for_patch_agent:
        lines.append("")
        lines.append("Guidance for improvement:")
        lines.append(sim_result.repair_guidance_for_patch_agent)
    if sim_result.simulation_findings:
        lines.append("")
        lines.append("Specific issues:")
        for f in sim_result.simulation_findings[:5]:
            lines.append(f"  [{f.severity.upper()}] {f.category}: {f.description}")
    lines.append("")
    lines.append(
        "Please produce a new, improved patch that addresses these issues. "
        "Be minimal — only change what is strictly necessary to fix the vulnerability."
    )
    return "\n".join(lines)


def _classify_failure(
    all_attempts: list[RepairLoopAttempt],
    final_sim: PatchSimulationResult,
) -> tuple[str, str]:
    """Classify the final failure tier and termination reason.

    Returns (recommended_tier, termination_reason).
    """
    termination_reason = "max_attempts_reached"

    # Check if any attempt had a safe-but-rejected patch (safe = no behavior change).
    any_safe = any(
        a.simulation_result.behavior_preserved and not a.simulation_result.new_risks
        for a in all_attempts
        if a.simulation_result is not None
    )

    # If behavior was preserved in any attempt but confidence/policy blocked it → Tier-2.
    if any_safe:
        return "TIER_2", termination_reason

    # All attempts broke behavior or introduced new risks → Tier-3.
    return "TIER_3", termination_reason
