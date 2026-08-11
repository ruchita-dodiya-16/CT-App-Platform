"""Verifier-grounded repair loop.

Flow:
1. Generate N initial candidates through gateway.
2. Run safety checks on each candidate.
3. Validate each candidate using the injected validate_fn callback.
4. Rank candidates.
5. If best candidate fails validation and repair_round < max_rounds:
   - Build LLMRepairRequest with structured validator feedback
   - Call gateway.repair_fix()
   - Safety check again
   - Validate again
   - Re-rank
6. Stop after max_repair_rounds (default 3).
7. Return LLMDecision.

Key constraints:
- The repair loop produces candidates only — it does NOT assign tiers.
- Final tier assignment is performed deterministically by the policy
  evaluator (``policy/evaluator.py``) after validation and simulation.
- ``LLMDecision.allowed_tier`` defaults to ``"TIER_2"``; the evaluator
  may promote to ``"TIER_1"`` when all strict gates pass.
- Repair only runs when there is concrete validator feedback.
- Budget is checked before every gateway call.
- Malformed/empty responses are handled gracefully.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from project_analysis.Auto.llm.budget import BudgetTracker
from project_analysis.Auto.llm.candidate import enrich_with_safety, enrich_with_validation, normalize_candidate
from project_analysis.Auto.llm.config import LLMConfig
from project_analysis.Auto.llm.contracts import (
    LLMDecision,
    LLMFixCandidate,
    LLMFixRequest,
    LLMRepairRequest,
    LLMResponse,
)
from project_analysis.Auto.llm.gateway import LLMGateway
from project_analysis.Auto.llm.prompts import build_generate_prompt, build_repair_prompt
from project_analysis.Auto.llm.ranking import rank_candidates
from project_analysis.Auto.llm.safety import SafetyResult, check_candidate
from project_analysis.Auto.llm.telemetry import (
    log_budget_exceeded,
    log_candidate_rejected,
    log_candidate_selected,
    log_generate_completed,
    log_generate_started,
    log_repair_completed,
    log_repair_started,
    log_safety_failure,
)

logger = logging.getLogger(__name__)

# ValidationFn signature: (language, original_code, modified_code, diff, finding) -> (ValidationResults, ExploitValidation)
ValidationFn = Callable[..., tuple[Any, Any]]


def run_llm_fix_pipeline(
    request: LLMFixRequest,
    gateway: LLMGateway,
    config: LLMConfig,
    budget: BudgetTracker,
    validate_fn: ValidationFn | None = None,
) -> LLMDecision:
    """Main entry point for the LLM fix pipeline.

    Args:
        request: The fix request with finding + source code.
        gateway: LLMGateway implementation (real or fake).
        config: LLMConfig with budget/round limits.
        budget: BudgetTracker that enforces token/cost limits.
        validate_fn: Optional validation callback. Signature:
            (language, original_code, modified_code, diff, finding) -> (ValidationResults, Any)
            If None, validation is skipped (candidates are treated as unvalidated).

    Returns:
        LLMDecision with selected_candidate=None if all candidates fail.
        allowed_tier defaults to TIER_2; the policy evaluator assigns the
        final tier after simulation and validation.
    """
    finding_id = _get_finding_id(request.finding)
    prompt_dir = config.prompt_dir

    log_generate_started(
        finding_id=finding_id,
        provider=config.provider,
        model=config.model,
        max_candidates=config.max_candidates,
    )

    # --- Phase 1: Check budget before first call ---
    ok, reason = budget.can_generate()
    if not ok:
        log_budget_exceeded(
            finding_id=finding_id,
            reason=reason,
            total_tokens=budget.total_tokens,
            estimated_cost_usd=budget.estimated_cost_usd,
        )
        return LLMDecision(
            selected_candidate=None,
            rejected_candidates=[],
            reasons=[f"budget_exceeded_before_generate: {reason}"],
            requires_human_review=True,
            allowed_tier="TIER_2",
        )

    # --- Phase 2: Generate initial candidates ---
    try:
        prompt_text, prompt_ver = build_generate_prompt(request, prompt_dir)
        response: LLMResponse = gateway.generate_fix(request, prompt=prompt_text, prompt_version=prompt_ver)
        budget.record_usage(response.usage, is_repair=False)
    except Exception as exc:
        logger.warning("LLM generate_fix failed for finding=%s: %s", finding_id, type(exc).__name__)
        return LLMDecision(
            selected_candidate=None,
            rejected_candidates=[],
            reasons=[f"generate_failed: {type(exc).__name__}"],
            requires_human_review=True,
            allowed_tier="TIER_2",
        )

    log_generate_completed(
        finding_id=finding_id,
        model=response.model,
        candidates_returned=len(response.candidates),
        total_tokens=budget.total_tokens,
        estimated_cost_usd=budget.estimated_cost_usd,
    )

    if not response.candidates:
        return LLMDecision(
            selected_candidate=None,
            rejected_candidates=[],
            reasons=["generate_returned_no_candidates"],
            requires_human_review=True,
            allowed_tier="TIER_2",
        )

    # --- Phase 3: Normalize, safety-check, validate initial candidates ---
    candidates = _normalize_response(
        response=response,
        finding_id=finding_id,
        prompt_version=prompt_ver,
        repair_round=0,
    )
    _run_safety_and_validation(
        candidates=candidates,
        request=request,
        validate_fn=validate_fn,
        finding_id=finding_id,
    )

    # --- Phase 4: Initial ranking ---
    decision = rank_candidates(candidates, finding_id=finding_id)

    if decision.selected_candidate is not None and _candidate_passes(decision.selected_candidate):
        log_candidate_selected(
            finding_id=finding_id,
            candidate_id=decision.selected_candidate.candidate_id,
            confidence=decision.selected_candidate.confidence,
            repair_round=0,
        )
        return decision

    # --- Phase 5: Repair loop ---
    all_candidates: list[LLMFixCandidate] = list(candidates)
    repair_round = 0

    while repair_round < config.max_repair_rounds:
        repair_round += 1

        # Budget check before repair
        ok, reason = budget.can_repair()
        if not ok:
            log_budget_exceeded(
                finding_id=finding_id,
                reason=reason,
                total_tokens=budget.total_tokens,
                estimated_cost_usd=budget.estimated_cost_usd,
            )
            break

        # Pick the "best" failed candidate to repair (highest score)
        failed_candidate = _pick_repair_target(all_candidates)
        if failed_candidate is None:
            break

        # Build feedback from validator results
        validator_feedback = _build_validator_feedback(failed_candidate)
        if not validator_feedback:
            logger.debug("No validator feedback available for repair round %d; stopping", repair_round)
            break

        log_repair_started(
            finding_id=finding_id,
            candidate_id=failed_candidate.candidate_id,
            repair_round=repair_round,
            validator_feedback_keys=list(validator_feedback.keys()),
        )

        repair_request = LLMRepairRequest(
            original_request=request,
            failed_candidate=failed_candidate,
            validator_feedback=validator_feedback,
            repair_round=repair_round,
        )

        try:
            repair_prompt, repair_pv = build_repair_prompt(repair_request, prompt_dir)
            repair_response = gateway.repair_fix(repair_request, prompt=repair_prompt, prompt_version=repair_pv)
            budget.record_usage(repair_response.usage, is_repair=True)
        except Exception as exc:
            logger.warning(
                "LLM repair_fix failed round=%d finding=%s: %s", repair_round, finding_id, type(exc).__name__
            )
            break

        if not repair_response.candidates:
            log_repair_completed(
                finding_id=finding_id,
                candidate_id=failed_candidate.candidate_id,
                repair_round=repair_round,
                success=False,
            )
            break

        repaired = _normalize_response(
            response=repair_response,
            finding_id=finding_id,
            prompt_version=repair_pv,
            repair_round=repair_round,
        )
        _run_safety_and_validation(
            candidates=repaired,
            request=request,
            validate_fn=validate_fn,
            finding_id=finding_id,
        )

        all_candidates.extend(repaired)
        decision = rank_candidates(all_candidates, finding_id=finding_id)

        log_repair_completed(
            finding_id=finding_id,
            candidate_id=failed_candidate.candidate_id,
            repair_round=repair_round,
            success=decision.selected_candidate is not None and _candidate_passes(decision.selected_candidate),
        )

        if decision.selected_candidate is not None and _candidate_passes(decision.selected_candidate):
            log_candidate_selected(
                finding_id=finding_id,
                candidate_id=decision.selected_candidate.candidate_id,
                confidence=decision.selected_candidate.confidence,
                repair_round=repair_round,
            )
            return decision

    # Return final decision (may have no selected candidate)
    final = rank_candidates(all_candidates, finding_id=finding_id)
    if final.selected_candidate is not None:
        log_candidate_selected(
            finding_id=finding_id,
            candidate_id=final.selected_candidate.candidate_id,
            confidence=final.selected_candidate.confidence,
            repair_round=final.selected_candidate.repair_round,
        )
    return final


def _normalize_response(
    response: LLMResponse,
    finding_id: str,
    prompt_version: str,
    repair_round: int,
) -> list[LLMFixCandidate]:
    """Normalize all candidates in a response, dropping malformed ones."""
    result = []
    for raw_c in response.candidates:
        if isinstance(raw_c, LLMFixCandidate):
            # Already typed (from fake gateway)
            raw_c.metadata.setdefault("generated_by", "llm")
            raw_c.metadata.setdefault("allowed_tier", "TIER_2")
            result.append(raw_c)
        else:
            normed = normalize_candidate(
                raw=raw_c if isinstance(raw_c, dict) else {},
                finding_id=finding_id,
                model=response.model,
                prompt_version=prompt_version,
                repair_round=repair_round,
            )
            if normed is not None:
                result.append(normed)
    return result


def _run_safety_and_validation(
    candidates: list[LLMFixCandidate],
    request: LLMFixRequest,
    validate_fn: ValidationFn | None,
    finding_id: str,
) -> None:
    """Mutate candidates in place with safety and validation results."""
    from project_analysis.Auto.diff_utils import apply_unified_diff

    for candidate in candidates:
        # Safety check
        safety: SafetyResult = check_candidate(
            candidate_data=candidate.to_dict(),
            original_code=request.source_code,
            source_path=request.source_path,
        )
        enrich_with_safety(
            candidate=candidate,
            safety_passed=safety.passed,
            safety_reasons=safety.reasons,
            safety_warnings=safety.warnings,
        )
        if not safety.passed:
            log_safety_failure(finding_id=finding_id, candidate_id=candidate.candidate_id, reasons=safety.reasons)
            continue

        # Validation (only if safety passed and validate_fn provided)
        if validate_fn is None:
            candidate.metadata["validation_status"] = "skipped"
            continue

        modified_code = apply_unified_diff(request.source_code, candidate.patch_unified_diff)
        if modified_code is None:
            enrich_with_validation(
                candidate=candidate,
                validation_passed=False,
                validation_status_dict={"diff_apply": "failed"},
            )
            log_candidate_rejected(
                finding_id=finding_id,
                candidate_id=candidate.candidate_id,
                reasons=["diff_apply_failed"],
            )
            continue

        try:
            language = request.language or "unknown"
            finding = request.finding if isinstance(request.finding, dict) else {}
            val_result, _ = validate_fn(
                language,
                request.source_code,
                modified_code,
                candidate.patch_unified_diff,
                finding,
            )
            val_passed = getattr(val_result, "passed", False)
            val_dict = {
                "syntax": getattr(val_result, "syntax", "unknown"),
                "static": getattr(val_result, "static", "unknown"),
                "semantic": getattr(val_result, "semantic", "unknown"),
                "safe": getattr(val_result, "safe", False),
                "exploit_replay": getattr(val_result, "exploit_replay", "not_run"),
                "diff_consistency": getattr(val_result, "diff_consistency", "unknown"),
            }
        except Exception as exc:
            logger.warning("validate_fn raised for candidate %s: %s", candidate.candidate_id, exc)
            enrich_with_validation(
                candidate=candidate,
                validation_passed=False,
                validation_status_dict={"error": str(exc)[:200]},
            )
            log_candidate_rejected(
                finding_id=finding_id,
                candidate_id=candidate.candidate_id,
                reasons=[f"validation_callback_error: {type(exc).__name__}"],
            )
            continue

        enrich_with_validation(
            candidate=candidate,
            validation_passed=val_passed,
            validation_status_dict=val_dict,
        )
        if not val_passed:
            log_candidate_rejected(
                finding_id=finding_id,
                candidate_id=candidate.candidate_id,
                reasons=["validation_failed"],
            )


def _candidate_passes(candidate: LLMFixCandidate) -> bool:
    """True iff safety passed and validation is pass or skipped (not fail)."""
    safety_ok = candidate.metadata.get("safety_status") == "pass"
    val_status = candidate.metadata.get("validation_status", "unknown")
    val_ok = val_status in ("pass", "skipped", "unknown")
    return safety_ok and val_ok


def _pick_repair_target(candidates: list[LLMFixCandidate]) -> LLMFixCandidate | None:
    """Pick the most promising failed candidate to attempt repair on.

    Prefer candidates that passed safety but failed validation (more fixable).
    """
    safety_pass_val_fail = [
        c
        for c in candidates
        if c.metadata.get("safety_status") == "pass" and c.metadata.get("validation_status") == "fail"
    ]
    if safety_pass_val_fail:
        return max(safety_pass_val_fail, key=lambda c: c.confidence)

    # Fall back to any candidate that has safety pass
    safety_pass = [c for c in candidates if c.metadata.get("safety_status") == "pass"]
    if safety_pass:
        return max(safety_pass, key=lambda c: c.confidence)

    return None


def _build_validator_feedback(candidate: LLMFixCandidate) -> dict[str, Any]:
    """Build structured validator feedback from candidate metadata."""
    feedback: dict[str, Any] = {}
    val_detail = candidate.metadata.get("validation_detail", {}) or {}
    if val_detail:
        feedback.update(val_detail)

    safety_reasons = candidate.metadata.get("safety_reasons", [])
    if safety_reasons:
        feedback["safety_reasons"] = safety_reasons

    safety_warnings = candidate.metadata.get("safety_warnings", [])
    if safety_warnings:
        feedback["safety_warnings"] = safety_warnings

    if not feedback:
        feedback["validation_status"] = candidate.metadata.get("validation_status", "unknown")

    return feedback


def _get_finding_id(finding: Any) -> str:
    if isinstance(finding, dict):
        return str(finding.get("id", "") or finding.get("finding_id", "") or "unknown")
    return "unknown"
