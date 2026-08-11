"""Policy evaluators for AutoFix confidence scoring and tier assignment.

Public API
----------
score_confidence_v2(candidate, validation, evidence, policy=None)
    -> ConfidenceDecision

assign_tier_v2(candidate, validation, evidence, confidence, policy=None)
    -> TierDecision

Design goals
------------
* Deterministic: same inputs → same outputs.  No LLM calls, no I/O.
* Fully auditable: every score delta is tracked in ConfidenceDecision.adjustments.
* Graph-ready: evidence injected through EvidenceSummary; no KG imports here.
* Policy-driven: all thresholds / adjustments read from the YAML policy dict.
* Evidence-skipped for stubs: when evidence.is_stub is True, all evidence-based
  adjustments and gates are skipped to preserve backward compatibility.
* LLM parity: LLM-generated candidates may reach Tier-1 when all safety gates
  pass (same promotion path as deterministic patches).
"""

from __future__ import annotations

from typing import Any

from project_analysis.Auto.policy import reasons as R
from project_analysis.Auto.policy.contracts import (
    ConfidenceAdjustment,
    ConfidenceDecision,
    EvidenceSummary,
    FixCandidateSummary,
    TierDecision,
    ValidationSummary,
)

# Module-level imports of policy defaults that tests may patch.
# These are imported here so that test code can do:
#   patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", ...)
# All functions below delegate to defaults.py and are importable at module level.
from project_analysis.Auto.policy.defaults import (  # noqa: E402
    allow_large_patch_if_sim_strong,
    enable_llm_tier1,
    fail_on_partial_evidence,
    llm_max_tier,
    require_ci_for_automerge,
    require_simulation_for_llm,
    require_test_coverage_for_tier1,
)
from project_analysis.Auto.policy.loader import load_confidence_policy, load_tiering_policy

# ---------------------------------------------------------------------------
# Confidence evaluator
# ---------------------------------------------------------------------------


def score_confidence_v2(
    candidate: FixCandidateSummary,
    validation: ValidationSummary,
    evidence: EvidenceSummary,
    policy: dict[str, Any] | None = None,
) -> ConfidenceDecision:
    """Compute a confidence score with a full audit trail.

    Algorithm
    ---------
    1. Base score from candidate.base_pattern_confidence (or policy YAML).
    2. Validation bonuses / penalties.
    3. Exploit replay confidence blending.
    4. Exploit status penalties.
    5. Diff size adjustment.
    6. AI / LLM source penalty.
    7. Exploit-type / severity adjustments.
    8. Evidence adjustments (skipped when evidence.is_stub).
    9. Caps (LLM cap always; evidence caps skipped for stub).
    10. Clamp to [0.0, 1.0].
    """
    if policy is None:
        policy = load_confidence_policy()

    adjustments: list[ConfidenceAdjustment] = []
    capped_by: list[str] = []

    # --- Step 1: Base score ---
    if candidate.base_pattern_confidence is not None:
        base_score = candidate.base_pattern_confidence
    else:
        base_scores = policy.get("base_scores", {})
        src = candidate.source or "default"
        base_score = float(base_scores.get(src, base_scores.get("default", 0.60)))
    score = base_score

    # --- Step 2: Validation adjustments ---
    val_cfg = policy.get("validation", {})
    if validation.all_required_passed:
        delta = float(val_cfg.get("all_passed_bonus", 0.08))
        if delta:
            adjustments.append(ConfidenceAdjustment("validation_all_passed", delta, "validation_all_passed_bonus"))
            score += delta
    else:
        _add_if(
            adjustments,
            "syntax_fail",
            not validation.syntax_passed,
            float(val_cfg.get("syntax_fail_penalty", -0.25)),
            R.SYNTAX_VALIDATION_FAILED,
        )
        _add_if(
            adjustments,
            "static_fail",
            not validation.static_passed,
            float(val_cfg.get("static_fail_penalty", -0.20)),
            R.STATIC_VALIDATION_FAILED,
        )
        _add_if(
            adjustments,
            "semantic_fail",
            not validation.semantic_passed,
            float(val_cfg.get("semantic_fail_penalty", -0.10)),
            R.SEMANTIC_VALIDATION_FAILED,
        )
        _add_if(
            adjustments,
            "exploit_replay_fail",
            not validation.exploit_replay_passed,
            float(val_cfg.get("exploit_replay_fail_penalty", -0.12)),
            R.EXPLOIT_REPLAY_FAILED,
        )
        _add_if(
            adjustments,
            "invariants_fail",
            not validation.invariants_passed,
            float(val_cfg.get("invariants_fail_penalty", -0.08)),
            R.INVARIANTS_FAILED,
        )
        _add_if(
            adjustments,
            "diff_consistency_fail",
            not validation.diff_consistency_passed,
            float(val_cfg.get("diff_consistency_fail_penalty", -0.15)),
            R.DIFF_CONSISTENCY_FAILED,
        )
        score += sum(a.delta for a in adjustments)

    # --- Step 3: Exploit replay confidence blending ---
    # Only when exploit_replay_confidence is available (ExploitValidation was
    # provided).  This reproduces: score += (ev.confidence - 0.5) * 0.14
    if validation.exploit_replay_confidence is not None:
        weight = float(val_cfg.get("exploit_confidence_blend_weight", 0.14))
        delta = (validation.exploit_replay_confidence - 0.5) * weight
        adj = ConfidenceAdjustment("exploit_confidence_blend", delta, "exploit_confidence_blend")
        adjustments.append(adj)
        score += delta

        # --- Step 4: Exploit status penalties ---
        er = (validation.exploit_replay_status or "").lower()
        if er == "fail":
            delta = float(val_cfg.get("exploit_not_blocked_penalty", -0.10))
            adj = ConfidenceAdjustment("exploit_not_blocked", delta, "exploit_not_blocked")
            adjustments.append(adj)
            score += delta
        elif er == "unknown":
            delta = float(val_cfg.get("exploit_unknown_penalty", -0.05))
            adj = ConfidenceAdjustment("exploit_status_unknown", delta, "exploit_status_unknown")
            adjustments.append(adj)
            score += delta

    # --- Step 5: Diff size adjustment ---
    diff_cfg = policy.get("diff_size", {})
    lines = candidate.diff_changed_lines
    if lines is not None:
        small_max = int(diff_cfg.get("small_max_lines", 12))
        large_min = int(diff_cfg.get("large_min_lines", 40))
        if 0 < lines <= small_max:
            delta = float(diff_cfg.get("small_bonus", 0.05))
            adjustments.append(ConfidenceAdjustment("small_diff_bonus", delta, "small_diff_bonus"))
            score += delta
        elif lines > large_min:
            delta = float(diff_cfg.get("large_penalty", -0.10))
            adjustments.append(ConfidenceAdjustment("large_diff_penalty", delta, "large_diff_penalty"))
            score += delta

    # --- Step 6: Optional AI / LLM source penalty (default 0 — no structural cap) ---
    if candidate.is_llm_generated:
        delta = float(policy.get("ai_penalty", 0))
        if delta != 0.0:
            adjustments.append(ConfidenceAdjustment("llm_source_penalty", delta, R.LLM_CANDIDATES_CANNOT_BE_TIER1))
            score += delta

    # --- Step 7: Exploit-type / severity adjustments ---
    sev_cfg = policy.get("severity", {})
    exploit_type_str = str(candidate.metadata.get("exploit_type", "")).upper()
    if exploit_type_str == "RCE":
        delta = float(sev_cfg.get("rce_penalty", -0.05))
        adjustments.append(ConfidenceAdjustment("rce_exploit_type_penalty", delta, "rce_exploit_type_penalty"))
        score += delta
    elif exploit_type_str == "AUTH_BYPASS":
        # Additional penalty when auth bypass exploit and replay is uncertain.
        er = (validation.exploit_replay_status or "").lower()
        if er == "unknown":
            delta = float(sev_cfg.get("auth_bypass_unknown_replay_penalty", -0.04))
            adjustments.append(
                ConfidenceAdjustment(
                    "auth_bypass_unknown_replay",
                    delta,
                    "auth_bypass_unknown_replay_penalty",
                )
            )
            score += delta

    # --- Step 8: Evidence adjustments (skip for stub evidence) ---
    if not evidence.is_stub:
        ev_cfg = policy.get("evidence", {})
        if evidence.has_tests:
            delta = float(ev_cfg.get("has_tests_bonus", 0.03))
            adjustments.append(ConfidenceAdjustment("evidence_has_tests", delta, "evidence_has_tests_bonus"))
            score += delta
        if evidence.has_owner:
            delta = float(ev_cfg.get("has_owner_bonus", 0.02))
            adjustments.append(ConfidenceAdjustment("evidence_has_owner", delta, "evidence_has_owner_bonus"))
            score += delta
        if evidence.partial:
            delta = float(ev_cfg.get("partial_penalty", -0.05))
            adjustments.append(ConfidenceAdjustment("partial_evidence_penalty", delta, R.PARTIAL_EVIDENCE_CAP))
            score += delta
        if evidence.unhealthy_sources:
            per_src = float(ev_cfg.get("unhealthy_source_penalty_per_source", -0.03))
            delta = per_src * len(evidence.unhealthy_sources)
            adjustments.append(ConfidenceAdjustment("unhealthy_sources_penalty", delta, "unhealthy_evidence_source"))
            score += delta
        if evidence.recent_incidents:
            delta = float(ev_cfg.get("recent_incidents_penalty", -0.05))
            adjustments.append(ConfidenceAdjustment("recent_incidents_penalty", delta, R.RECENT_INCIDENTS_CAP))
            score += delta
        if evidence.is_hot_path and not evidence.has_tests:
            delta = float(ev_cfg.get("hot_path_no_tests_penalty", -0.05))
            adjustments.append(ConfidenceAdjustment("hot_path_no_tests_penalty", delta, R.HOT_PATH_WITHOUT_TESTS))
            score += delta

    # --- Step 9: Apply caps ---
    caps = policy.get("caps", {})

    # LLM score cap (default 1.0 — disabled; tier decided by gates, not score cap).
    if candidate.is_llm_generated:
        cap = float(caps.get("llm_max_score", 1.0))
        if cap < 1.0 and score > cap:
            capped_by.append(R.LLM_CANDIDATES_CANNOT_BE_TIER1)
            score = cap

    # Unknown source cap: always applies.
    if (candidate.source or "").lower() == "unknown":
        cap = float(caps.get("unknown_source_max_score", 0.70))
        if score > cap:
            capped_by.append(R.UNKNOWN_CANDIDATE_SOURCE)
            score = cap

    # Evidence caps: only when real evidence.
    if not evidence.is_stub:
        if evidence.partial:
            cap = float(caps.get("partial_evidence_max_score", 0.90))
            if score > cap:
                capped_by.append(R.PARTIAL_EVIDENCE_CAP)
                score = cap
        if evidence.recent_incidents:
            cap = float(caps.get("recent_incidents_max_score", 0.85))
            if score > cap:
                capped_by.append(R.RECENT_INCIDENTS_CAP)
                score = cap

    # --- Step 10: Clamp ---
    clamp = policy.get("clamp", {})
    score = max(float(clamp.get("min", 0.0)), min(float(clamp.get("max", 1.0)), score))
    score = round(score, 4)

    reasons = tuple(R.POLICY_CAP_APPLIED for _ in capped_by) if capped_by else ()

    return ConfidenceDecision(
        score=score,
        base_score=base_score,
        adjustments=tuple(adjustments),
        reasons=reasons,
        capped_by=tuple(capped_by),
    )


# ---------------------------------------------------------------------------
# Tier evaluator
# ---------------------------------------------------------------------------


def assign_tier_v2(
    candidate: FixCandidateSummary,
    validation: ValidationSummary,
    evidence: EvidenceSummary,
    confidence: ConfidenceDecision | float,
    policy: dict[str, Any] | None = None,
) -> TierDecision:
    """Assign a tier based on candidate metadata, validation, evidence, and policy.

    Tier determination order
    ------------------------
    1. Hard Tier-3 gates (no patch, unsafe, syntax/static fail).
    2. Source max-tier gate (unknown / policy-disabled LLM only).
    3. Evaluate Tier-1 candidacy (all hard gates must pass).
    4. Check confidence floor and exploit-type / severity floors.
    5. Evidence / env-var gates (skipped for stub evidence).
    6. Assign Tier-1 or Tier-2 based on accumulated issues.
    """
    if policy is None:
        policy = load_tiering_policy()

    conf_score = confidence.score if isinstance(confidence, ConfidenceDecision) else float(confidence)

    thresholds = policy.get("thresholds", {})
    gates = policy.get("tier1_hard_gates", {})
    diff_cfg = policy.get("diff", {})
    source_max = policy.get("source_max_tier", {})

    # --- Step 1: Hard Tier-3 gates ---
    if not candidate.has_patch:
        return TierDecision(
            tier="TIER_3",
            reasons=(R.TIER3_ADVISORY_ONLY, "no_patch"),
            confidence_score=conf_score,
            required_human_review=False,
        )

    if not validation.patch_safety_passed:
        return TierDecision(
            tier="TIER_3",
            reasons=(R.TIER3_ADVISORY_ONLY, R.PATCH_SAFETY_FAILED),
            confidence_score=conf_score,
            required_human_review=False,
        )

    hard_tier3_failures: list[str] = []
    # Syntax failure is a hard Tier-3 gate. Static failure caps at Tier-2 when syntax
    # passes — a reviewable patch may still be opened for human review.
    if not validation.syntax_passed:
        hard_tier3_failures.append(R.SYNTAX_VALIDATION_FAILED)
    if hard_tier3_failures:
        return TierDecision(
            tier="TIER_3",
            reasons=(R.TIER3_ADVISORY_ONLY, *hard_tier3_failures),
            confidence_score=conf_score,
            required_human_review=False,
        )

    # If the syntax tool was unavailable we allow the patch to proceed but
    # enforce a Tier-2 cap so human review covers the unverified syntax.
    if getattr(validation, "syntax_tool_unavailable", False):
        return TierDecision(
            tier="TIER_2",
            reasons=("validation_tool_unavailable", R.TIER2_REVIEW_REQUIRED),
            confidence_score=conf_score,
            required_human_review=True,
        )

    # --- Step 2: Source max-tier gate (always applies) ---
    # Import here (not inside sub-blocks) to prevent UnboundLocalError when
    # referencing enable_llm_tier1 in the Step 3 block below.

    # bounded_llm may reach Tier-1 only when AUTOFIX_ENABLE_LLM_TIER1=true.
    if candidate.is_bounded_llm:
        if not enable_llm_tier1():
            # Fail-closed: bounded_llm cannot be Tier-1 by default.
            return TierDecision(
                tier="TIER_2",
                reasons=(R.LLM_TIER1_DISABLED_BY_POLICY, R.TIER2_REVIEW_REQUIRED),
                confidence_score=conf_score,
                required_human_review=True,
            )
        # LLM Tier-1 enabled: proceed to gate evaluation below.

    elif (candidate.source or "").lower() == "hybrid_llm":
        # hybrid_llm may reach Tier-1 only when AUTOFIX_ALLOW_HYBRID_LLM_TIER1=true.
        from project_analysis.Auto.policy.defaults import allow_hybrid_llm_tier1

        if not allow_hybrid_llm_tier1():
            return TierDecision(
                tier="TIER_2",
                reasons=(R.LLM_CANDIDATES_CANNOT_BE_TIER1, R.TIER2_REVIEW_REQUIRED),
                confidence_score=conf_score,
                required_human_review=True,
            )
        # Hybrid LLM Tier-1 enabled: proceed to gate evaluation below.
        # Simulation is mandatory for hybrid LLM — enforced in bounded-LLM
        # gate (Step 3b) which also applies here when the source merits it.

    elif candidate.is_llm_generated:
        # Plain LLM source: honour AUTOFIX_POLICY_LLM_MAX_TIER when wired,
        # otherwise fall back to the YAML source_max_tier["llm"] setting.
        from project_analysis.Auto.policy.defaults import llm_max_tier as _lmt

        effective_max = _lmt()  # env var takes priority
        if effective_max == "TIER_2":
            # Also check YAML for completeness.
            yaml_max = str(source_max.get("llm", "TIER_2")).upper()
            if yaml_max != "TIER_1":
                return TierDecision(
                    tier="TIER_2",
                    reasons=(R.LLM_CANDIDATES_CANNOT_BE_TIER1, R.TIER2_REVIEW_REQUIRED),
                    confidence_score=conf_score,
                    required_human_review=True,
                )
        elif effective_max == "TIER_3":
            return TierDecision(
                tier="TIER_3",
                reasons=(R.LLM_CANDIDATES_CANNOT_BE_TIER1, R.TIER3_ADVISORY_ONLY),
                confidence_score=conf_score,
                required_human_review=False,
            )
        # effective_max == "TIER_1": proceed to gate evaluation below.

    if (candidate.source or "").lower() == "unknown":
        max_t = str(source_max.get("unknown", "TIER_2")).upper()
        if max_t != "TIER_1":
            return TierDecision(
                tier="TIER_2",
                reasons=(R.UNKNOWN_CANDIDATE_SOURCE, R.TIER2_REVIEW_REQUIRED),
                confidence_score=conf_score,
                required_human_review=True,
            )

    # --- Step 3: LLM global disable check ---
    # If AUTOFIX_ENABLE_LLM_TIER1=false, cap all LLM sources at Tier-2.
    _is_llm_source = candidate.is_llm_generated or candidate.is_bounded_llm
    if _is_llm_source:
        if not enable_llm_tier1():
            return TierDecision(
                tier="TIER_2",
                reasons=(R.LLM_TIER1_DISABLED_BY_POLICY, R.TIER2_REVIEW_REQUIRED),
                confidence_score=conf_score,
                required_human_review=True,
            )

        # Check AUTOFIX_POLICY_LLM_MAX_TIER for plain LLM sources.
        if candidate.is_llm_generated and not candidate.is_bounded_llm:
            effective_max = llm_max_tier()
            if effective_max == "TIER_2":
                yaml_max = str(source_max.get("llm", "TIER_1")).upper()
                if yaml_max != "TIER_1":
                    return TierDecision(
                        tier="TIER_2",
                        reasons=(R.LLM_CANDIDATES_CANNOT_BE_TIER1, R.TIER2_REVIEW_REQUIRED),
                        confidence_score=conf_score,
                        required_human_review=True,
                    )
            elif effective_max == "TIER_3":
                return TierDecision(
                    tier="TIER_3",
                    reasons=(R.LLM_CANDIDATES_CANNOT_BE_TIER1, R.TIER3_ADVISORY_ONLY),
                    confidence_score=conf_score,
                    required_human_review=False,
                )

    # --- Step 4: Collect Tier-2 reasons (failure → cannot be Tier-1) ---
    tier2_reasons: list[str] = []

    # Source must be "deterministic" or (when policy enables it) an LLM source.
    if gates.get("requires_deterministic_source", True):
        from project_analysis.Auto.policy.defaults import allow_hybrid_llm_tier1 as _ahlt
        from project_analysis.Auto.policy.defaults import enable_llm_tier1 as _elt
        from project_analysis.Auto.policy.defaults import llm_max_tier as _lmt

        allowed_sources = {
            "deterministic",
            "deterministic_ast",
            "deterministic_regex",
            "deterministic_ast_regex_hybrid",
            "codemod",
        }
        if _elt():
            allowed_sources.add("bounded_llm")
        if _ahlt():
            allowed_sources.add("hybrid_llm")
        if _lmt() == "TIER_1":
            allowed_sources.add("llm")

        if candidate.source not in allowed_sources:
            if candidate.source == "codemod":
                tier2_reasons.append("uncertain_fix_non_deterministic")
            else:
                tier2_reasons.append(R.UNKNOWN_CANDIDATE_SOURCE)

    # Exploit must be confirmed BLOCKED.
    # When simulation passed with high confidence, missing/unknown exploit
    # status is acceptable — the simulation acts as the primary safety gate.
    _sim_strongly_passed = (
        candidate.simulation_passed is True and float(candidate.metadata.get("simulation_confidence", 0.0)) >= 0.70
    )
    if gates.get("requires_exploit_blocked", True):
        exploit_status_str = str(candidate.metadata.get("exploit_status", "")).upper()
        if exploit_status_str != "BLOCKED":
            if exploit_status_str == "NOT_BLOCKED":
                # Actual exploit probe confirmed NOT_BLOCKED — hard Tier-2 blocker
                # regardless of simulation result.
                tier2_reasons.append("exploit_not_blocked")
            elif exploit_status_str == "" and not _sim_strongly_passed:
                # No ExploitValidation available and simulation did not compensate.
                tier2_reasons.append("exploit_status_missing")
            elif exploit_status_str not in ("", "BLOCKED") and not _sim_strongly_passed:
                # Probe returned an unexpected status and simulation did not compensate.
                tier2_reasons.append("exploit_status_unknown")
            # When simulation strongly passed, skip the exploit_status_missing/unknown
            # penalty — simulation is the primary safety gate in VFS/zero-probe mode.

    # Exploit replay string check.
    # "fail" (NOT_BLOCKED replay) always blocks Tier-1.
    # "not_run" (no probe configured) only blocks Tier-1 when simulation has NOT
    # passed — in VFS/NoopSandbox mode simulation is the equivalent safety check.
    if gates.get("requires_exploit_replay_not_failed", True):
        er_str = (validation.exploit_replay_status or "not_run").lower()
        if er_str == "fail":
            tier2_reasons.append(R.EXPLOIT_REPLAY_FAILED)
        elif er_str == "not_run" and not _sim_strongly_passed:
            # Probe was not run AND simulation did not strongly confirm safety.
            # Deterministic/codemod fixes with full validation pass are not blocked.
            _src = (candidate.source or "").lower()
            _validated_deterministic = (
                _src
                in (
                    "deterministic",
                    "deterministic_ast",
                    "deterministic_regex",
                    "deterministic_ast_regex_hybrid",
                    "codemod",
                )
                and validation.all_required_passed
            )
            if not _validated_deterministic:
                tier2_reasons.append("exploit_replay_not_run")

    # Static validation failure blocks Tier-1 but allows Tier-2 review PRs.
    if not validation.static_passed:
        tier2_reasons.append(R.STATIC_VALIDATION_FAILED)

    # Full validation pass required.
    if not validation.all_required_passed:
        tier2_reasons.append("partial_validation")

    # Semantic pass required for Tier-1.
    if not validation.semantic_passed:
        tier2_reasons.append(R.SEMANTIC_VALIDATION_FAILED)

    # Diff consistency.
    if gates.get("requires_diff_consistency_pass", True) and not validation.diff_consistency_passed:
        tier2_reasons.append(R.DIFF_CONSISTENCY_FAILED)

    # Invariants.
    if not validation.invariants_passed:
        tier2_reasons.append(R.INVARIANTS_FAILED)

    # Diff size: apply base limit then check sim-override escape hatch.
    # Prefer runtime env-driven limit over YAML; YAML is the documented default but
    # the policy defaults module may have been overridden via env var.
    from project_analysis.Auto.policy.defaults import max_tier1_changed_lines as _max_lines_fn
    from project_analysis.Auto.policy.defaults import max_tier1_files as _max_files_fn

    max_lines = max(int(diff_cfg.get("max_tier1_changed_lines", 150)), _max_lines_fn())
    # Use the larger of YAML and env so that raising the env var always works
    # but a tighter YAML still enforces safety if the admin set it below env.
    max_lines = min(max_lines, _max_lines_fn()) if _max_lines_fn() > 0 else max_lines
    # Simpler: env default takes precedence when it differs from YAML default
    _env_max_lines = _max_lines_fn()
    _yaml_max_lines = int(diff_cfg.get("max_tier1_changed_lines", 150))
    max_lines = _env_max_lines  # env always wins (operator controls this)

    sim_override_lines = int(diff_cfg.get("max_tier1_changed_lines_sim_override", 200))
    lines = candidate.diff_changed_lines

    if lines is not None and lines > max_lines:
        # Check sim-override: exceptional simulation confidence can relax the limit.
        sim_confidence = float(candidate.metadata.get("simulation_confidence", 0.0))
        sim_override_threshold = float(thresholds.get("tier1_sim_override_confidence", 0.90))
        _sim_passed = candidate.simulation_passed

        _override_eligible = (
            allow_large_patch_if_sim_strong()
            and _is_llm_source
            and _sim_passed is True
            and sim_confidence >= sim_override_threshold
            and lines <= sim_override_lines
        )
        if not _override_eligible:
            tier2_reasons.append(R.DIFF_TOO_LARGE_FOR_TIER1)

    # Files touched: use runtime env default (defaults.max_tier1_files), falling back to YAML.
    max_files = _max_files_fn()
    if max_files == 1:
        # Only fall back to YAML if env gives the old default of 1 (unchanged) —
        # honour YAML when it allows more files.
        max_files = max(max_files, int(gates.get("max_files_touched", 1)))
    if candidate.files_touched > max_files:
        tier2_reasons.append(R.TOO_MANY_FILES_FOR_TIER1)

    # Simulation gate for LLM sources: when simulation_passed is populated
    # (repair_loop_v2 always populates it), treat False as a Tier-2 blocker.
    # Also respect the explicit require_simulation_for_llm policy flag.
    if _is_llm_source:
        sim = candidate.simulation_passed
        if sim is False:
            # Simulation explicitly failed — block Tier-1.
            tier2_reasons.append(R.SIMULATION_FAILED)
        elif sim is None and require_simulation_for_llm():
            # Sim was not run but is required by policy — fail-closed.
            tier2_reasons.append(R.SIMULATION_NOT_AVAILABLE)
        else:
            # sim is True — also check ci_risk from simulation metadata
            ci_risk = str(candidate.metadata.get("ci_risk") or "").lower()
            if ci_risk == "high":
                tier2_reasons.append("simulation_ci_risk_high")

    # --- Step 4: Confidence floor (only if still a Tier-1 candidate) ---
    if not tier2_reasons:
        floor = float(thresholds.get("tier1_confidence_floor", 0.70))
        if gates.get("requires_confidence_above_floor", True) and conf_score < floor:
            tier2_reasons.append(R.CONFIDENCE_BELOW_TIER1_THRESHOLD)
        else:
            # Check stricter floors for dangerous exploit types / severity.
            exploit_type_str = str(candidate.metadata.get("exploit_type", "")).upper()
            if exploit_type_str == "RCE":
                rce_floor = float(thresholds.get("tier1_rce_confidence_floor", 0.80))
                if conf_score < rce_floor:
                    tier2_reasons.append(R.CONFIDENCE_BELOW_TIER1_THRESHOLD)
            sev = (candidate.severity or "").lower()
            if sev in ("critical", "catastrophic"):
                crit_floor = float(thresholds.get("tier1_critical_confidence_floor", 0.80))
                if conf_score < crit_floor and R.CONFIDENCE_BELOW_TIER1_THRESHOLD not in tier2_reasons:
                    tier2_reasons.append(R.CONFIDENCE_BELOW_TIER1_THRESHOLD)

    # --- Step 5: Evidence / env-var gates (skip for stub evidence) ---
    if not tier2_reasons and not evidence.is_stub:
        if require_test_coverage_for_tier1() and not evidence.has_tests:
            tier2_reasons.append(R.NO_TEST_COVERAGE_EVIDENCE)
        if fail_on_partial_evidence() and evidence.partial:
            tier2_reasons.append(R.PARTIAL_EVIDENCE_CAP)
        if evidence.recent_incidents:
            tier2_reasons.append(R.RECENT_INCIDENTS_CAP)
        if evidence.is_hot_path and not evidence.has_tests:
            tier2_reasons.append(R.HOT_PATH_WITHOUT_TESTS)

    # --- Tier-3 escalation for large risky LLM patches ---
    # A large LLM patch targeting a critical/high severity finding where the
    # LLM simulation was run but confidence was low escalates to Tier-3 rather
    # than Tier-2.  This avoids opening low-confidence PRs for risky code.
    # Only fires when simulation was actually run (simulation_passed is not None)
    # so legacy paths without simulation are unaffected.
    # IMPORTANT: simulation verdict="doubtful" is NOT escalated to Tier 3 —
    # doubtful means the simulation was inconclusive, not that the patch is
    # dangerous.  A doubtful patch still gets Tier-2 (human review required).
    if tier2_reasons and _is_llm_source:
        tier3_cfg = policy.get("tier3_escalation", {})
        escalation_line_threshold = int(tier3_cfg.get("large_risky_patch_lines", 150))
        critical_severities = {
            s.lower() for s in tier3_cfg.get("critical_severities", ["critical", "catastrophic", "high"])
        }
        sim_conf_t3_threshold = float(tier3_cfg.get("sim_confidence_tier3_threshold", 0.85))
        sev_str = (candidate.severity or "").lower()

        _diff_is_large = lines is not None and lines > escalation_line_threshold
        _is_critical_sev = sev_str in critical_severities
        # Only escalate when simulation was actually run and gave a weak result.
        _sim_was_run = candidate.simulation_passed is not None
        _sim_conf = float(candidate.metadata.get("simulation_confidence", 0.0))
        _sim_not_strong = _sim_was_run and _sim_conf < sim_conf_t3_threshold
        # "doubtful" verdict caps at Tier 2, never escalates to Tier 3.
        _sim_verdict = str(candidate.metadata.get("simulation_status") or "").lower()
        _sim_is_doubtful = _sim_verdict == "doubtful"

        if _diff_is_large and _is_critical_sev and _sim_not_strong and not _sim_is_doubtful:
            return TierDecision(
                tier="TIER_3",
                reasons=(
                    R.TIER3_ADVISORY_ONLY,
                    R.DIFF_TOO_LARGE_FOR_TIER1,
                    "large_critical_patch_escalated_to_tier3",
                    *tier2_reasons,
                ),
                confidence_score=conf_score,
                required_human_review=False,
            )
        if _sim_is_doubtful and "simulation_doubtful" not in tier2_reasons:
            tier2_reasons.append("simulation_doubtful")

    # --- Final decision ---
    if not tier2_reasons:
        # Provisional Tier-1: CI/checks will be the final gate.
        _ci_required = require_ci_for_automerge()
        return TierDecision(
            tier="TIER_1",
            reasons=(R.TIER1_REQUIREMENTS_SATISFIED,),
            confidence_score=conf_score,
            required_human_review=False,
            ci_required_for_final=_ci_required,
        )

    # Tier-2: deduplicate while preserving insertion order.
    unique_reasons = list(dict.fromkeys(tier2_reasons))
    return TierDecision(
        tier="TIER_2",
        reasons=(*unique_reasons, R.TIER2_REVIEW_REQUIRED),
        confidence_score=conf_score,
        required_human_review=True,
    )


# ---------------------------------------------------------------------------
# Internal helper
# ---------------------------------------------------------------------------


def _add_if(
    adjustments: list[ConfidenceAdjustment],
    name: str,
    condition: bool,
    delta: float,
    reason: str,
) -> None:
    """Append a ConfidenceAdjustment when condition is True."""
    if condition:
        adjustments.append(ConfidenceAdjustment(name, delta, reason))
