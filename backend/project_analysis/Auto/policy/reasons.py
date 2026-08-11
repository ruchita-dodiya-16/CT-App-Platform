"""Stable reason string constants for AutoFix policy decisions.

Use these constants in Python code and tests instead of raw string literals.
YAML policy files may also reference these exact strings in their ``reasons``
sections.

Rules for adding a new reason:
  1. Add a module-level constant here with a descriptive name.
  2. Use the constant in ``evaluator.py``.
  3. Reference it from new tests.
  4. Never change the value of an existing constant — doing so breaks audit
     logs and downstream consumers that parse reason strings.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# LLM / source gates
# ---------------------------------------------------------------------------

#: LLM-generated candidates can never reach Tier-1.
LLM_CANDIDATES_CANNOT_BE_TIER1: str = "llm_candidates_cannot_be_tier1"

#: Candidate has unknown or unrecognised source — cannot be Tier-1.
UNKNOWN_CANDIDATE_SOURCE: str = "unknown_candidate_source"

# ---------------------------------------------------------------------------
# Evidence gates
# ---------------------------------------------------------------------------

#: Tier-1 blocked because evidence shows no test coverage and the env gate
#: AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1 is enabled.
NO_TEST_COVERAGE_EVIDENCE: str = "no_test_coverage_evidence"

#: Tier or confidence capped because evidence is partial (incomplete).
PARTIAL_EVIDENCE_CAP: str = "partial_evidence_cap"

#: Tier or confidence capped because recent security incidents were reported.
RECENT_INCIDENTS_CAP: str = "recent_incidents_cap"

#: Tier or confidence capped because code is on a hot path without test
#: coverage, making automated patching riskier.
HOT_PATH_WITHOUT_TESTS: str = "hot_path_without_tests"

#: Indicates that evidence is missing or stub (informational).
EVIDENCE_MISSING_OR_STUB: str = "evidence_missing_or_stub"

# ---------------------------------------------------------------------------
# Validation failures
# ---------------------------------------------------------------------------

#: Syntax validation failed on the patched code.
SYNTAX_VALIDATION_FAILED: str = "syntax_validation_failed"

#: Static analysis validation failed on the patched code.
STATIC_VALIDATION_FAILED: str = "static_validation_failed"

#: Semantic validation failed on the patched code.
SEMANTIC_VALIDATION_FAILED: str = "semantic_validation_failed"

#: Patch safety check failed (diff touches unrelated code or is too broad).
PATCH_SAFETY_FAILED: str = "patch_safety_failed"

#: Diff consistency check failed (diff does not apply cleanly).
DIFF_CONSISTENCY_FAILED: str = "diff_consistency_failed"

#: Exploit replay validation failed (exploit still works after the fix).
EXPLOIT_REPLAY_FAILED: str = "exploit_replay_failed"

#: Invariant checks failed on the patched code.
INVARIANTS_FAILED: str = "invariants_failed"

#: Validation summary was missing or could not be constructed.
VALIDATION_SUMMARY_MISSING: str = "validation_summary_missing"

# ---------------------------------------------------------------------------
# Confidence gates
# ---------------------------------------------------------------------------

#: Confidence score is below the Tier-1 threshold.
CONFIDENCE_BELOW_TIER1_THRESHOLD: str = "confidence_below_tier1_threshold"

# ---------------------------------------------------------------------------
# Diff / size gates
# ---------------------------------------------------------------------------

#: The diff has too many changed lines for Tier-1 (exceeds policy limit).
DIFF_TOO_LARGE_FOR_TIER1: str = "diff_too_large_for_tier1"

#: The patch touches too many files for Tier-1 (exceeds policy limit).
TOO_MANY_FILES_FOR_TIER1: str = "too_many_files_for_tier1"

# ---------------------------------------------------------------------------
# Tier outcomes
# ---------------------------------------------------------------------------

#: Human review is required before applying this fix.
REQUIRES_HUMAN_REVIEW: str = "requires_human_review"

#: All Tier-1 requirements were satisfied.
TIER1_REQUIREMENTS_SATISFIED: str = "tier1_requirements_satisfied"

#: Fix is usable but requires human review — classified as Tier-2.
TIER2_REVIEW_REQUIRED: str = "tier2_review_required"

#: No safe patch was produced — advisory only (Tier-3).
TIER3_ADVISORY_ONLY: str = "tier3_advisory_only"

# ---------------------------------------------------------------------------
# Policy meta
# ---------------------------------------------------------------------------

#: A policy cap was applied to the confidence score.
POLICY_CAP_APPLIED: str = "policy_cap_applied"

# ---------------------------------------------------------------------------
# Bounded LLM Tier-1 gates (new — do NOT change existing values above)
# ---------------------------------------------------------------------------

#: Bounded LLM Tier-1 is allowed for this candidate (all gates passed).
BOUNDED_LLM_TIER1_ALLOWED: str = "bounded_llm_tier1_allowed"

#: Bounded LLM candidate requires simulation to pass before Tier-1 is granted.
BOUNDED_LLM_SIMULATION_REQUIRED: str = "bounded_llm_simulation_required"

#: Bounded LLM candidate rejected — no deterministic pattern anchor was found.
BOUNDED_LLM_NO_DETERMINISTIC_ANCHOR: str = "bounded_llm_no_deterministic_anchor"

#: Bounded LLM Tier-1 is disabled by policy (AUTOFIX_ENABLE_LLM_TIER1=false).
LLM_TIER1_DISABLED_BY_POLICY: str = "llm_tier1_disabled_by_policy"

# ---------------------------------------------------------------------------
# Simulation gate
# ---------------------------------------------------------------------------

#: Post-apply simulation failed — patch is not safe to auto-merge.
SIMULATION_FAILED: str = "simulation_failed"

#: Post-apply simulation was not run — cannot auto-merge a bounded LLM patch.
SIMULATION_NOT_AVAILABLE: str = "simulation_not_available"

# ---------------------------------------------------------------------------
# Tier-2 never auto-merge
# ---------------------------------------------------------------------------

#: Tier-2 candidates must never be auto-merged, regardless of config.
TIER2_NEVER_AUTO_MERGE: str = "tier2_never_auto_merge"

# ---------------------------------------------------------------------------
# Hybrid LLM Tier-1 gates (new — do NOT change existing values above)
# ---------------------------------------------------------------------------

#: Hybrid LLM Tier-1 is allowed for this candidate (all gates passed).
HYBRID_LLM_TIER1_ALLOWED: str = "hybrid_llm_tier1_allowed"

#: LLM simulation is incomplete — cannot grant Tier-1 auto-merge.
LLM_SIMULATION_INCOMPLETE: str = "llm_simulation_incomplete"

#: LLM patch is too large (exceeds changed-line or file-count threshold).
LLM_PATCH_TOO_LARGE: str = "llm_patch_too_large"
