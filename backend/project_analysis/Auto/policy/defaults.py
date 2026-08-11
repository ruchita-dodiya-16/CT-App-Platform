"""Environment variable helpers for AutoFix policy configuration.

Env vars supported
------------------
AUTOFIX_CONFIDENCE_POLICY_PATH
    Optional path to an alternative confidence_policy.yaml.  When set, the
    loader uses this file instead of the package default.

AUTOFIX_TIERING_POLICY_PATH
    Optional path to an alternative tiering_policy.yaml.

AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1
    Boolean (0/1).  When "1", Tier-1 requires ``evidence.has_tests == True``.
    Default: "0" (off) for backward compatibility with callers that do not
    yet have a Context Graph providing real evidence.  Enable in production
    environments once real evidence is injected.

AUTOFIX_POLICY_FAIL_ON_PARTIAL_EVIDENCE
    Boolean (0/1).  When "1", partial evidence (``evidence.partial == True``
    and ``evidence.source != "stub"``) caps the tier at Tier-2.
    Default: "0" (off) for backward compatibility.

AUTOFIX_POLICY_LLM_MAX_TIER
    Maximum tier allowed for LLM-generated candidates.
    Default: "TIER_1".  Must be one of TIER_1, TIER_2, TIER_3.
    The evaluator (``assign_tier_v2``) reads this value via ``llm_max_tier()``
    and honours it for plain LLM sources when ``AUTOFIX_ENABLE_LLM_TIER1`` is
    also enabled.  Set to "TIER_2" to globally cap all LLM patches at Tier-2.

All boolean reads are deterministic: accepted values are 1/true/yes and
0/false/no (case-insensitive).  Unknown values emit a warning and fall back
to the documented default.
"""

from __future__ import annotations

import os
import warnings
from pathlib import Path


def _bool_env(name: str, default: bool) -> bool:
    """Read an env var as a boolean.  Unknown values warn and return default."""
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes"):
        return True
    if raw in ("0", "false", "no"):
        return False
    warnings.warn(
        f"AutoFix policy: unrecognised boolean value {name}={raw!r}; using default={default}",
        stacklevel=3,
    )
    return default


def require_test_coverage_for_tier1() -> bool:
    """AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1 — default: False.

    When True and real evidence is available (``evidence.source != "stub"``),
    Tier-1 requires ``evidence.has_tests == True``.
    """
    return _bool_env("AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1", False)


def fail_on_partial_evidence() -> bool:
    """AUTOFIX_POLICY_FAIL_ON_PARTIAL_EVIDENCE — default: False.

    When True and real evidence is available, partial evidence caps at Tier-2.
    """
    return _bool_env("AUTOFIX_POLICY_FAIL_ON_PARTIAL_EVIDENCE", False)


def llm_max_tier() -> str:
    """AUTOFIX_POLICY_LLM_MAX_TIER — default: "TIER_1".

    Must be one of TIER_1, TIER_2, TIER_3.  Values other than these three
    silently fall back to "TIER_1".  The evaluator reads this via
    ``llm_max_tier()`` for plain LLM sources (``source=="llm"``).
    Set to "TIER_2" to globally cap all plain LLM patches at Tier-2.
    """
    raw = os.getenv("AUTOFIX_POLICY_LLM_MAX_TIER", "TIER_1").strip().upper()
    if raw not in ("TIER_1", "TIER_2", "TIER_3"):
        return "TIER_1"
    return raw


def confidence_policy_path() -> Path | None:
    """AUTOFIX_CONFIDENCE_POLICY_PATH — optional override path or None."""
    raw = os.getenv("AUTOFIX_CONFIDENCE_POLICY_PATH", "").strip()
    return Path(raw) if raw else None


def tiering_policy_path() -> Path | None:
    """AUTOFIX_TIERING_POLICY_PATH — optional override path or None."""
    raw = os.getenv("AUTOFIX_TIERING_POLICY_PATH", "").strip()
    return Path(raw) if raw else None


# ---------------------------------------------------------------------------
# LLM-assisted tier patching policy
# ---------------------------------------------------------------------------


def enable_llm_tier1() -> bool:
    """AUTOFIX_ENABLE_LLM_TIER1 — default: True.

    When True, LLM-assisted patches (bounded_llm and, when
    ``AUTOFIX_ALLOW_HYBRID_LLM_TIER1`` is also set, hybrid_llm) may qualify
    for Tier-1 promotion if ALL strict Tier-1 gates pass: single file,
    ≤ line limit, simulation passed, deterministic anchor present (for
    bounded_llm), confidence ≥ 0.82, etc.

    Set to "0" / "false" to globally disable LLM Tier-1 promotion and revert
    to the conservative Tier-2-only behaviour.
    """
    return _bool_env("AUTOFIX_ENABLE_LLM_TIER1", True)


def enable_llm_patching() -> bool:
    """AUTOFIX_ENABLE_LLM_PATCHING — default: True.

    When False, all LLM patch generation is disabled (both bounded Tier-1 and
    hybrid Tier-2 paths).  Deterministic codemods still run.
    """
    return _bool_env("AUTOFIX_ENABLE_LLM_PATCHING", True)


def require_simulation_for_llm_tier1() -> bool:
    """AUTOFIX_REQUIRE_SIMULATION_FOR_LLM_TIER1 — default: True.

    When True, bounded LLM patches cannot auto-merge as Tier-1 unless the
    post-apply simulation gate passes. With repair_loop_v2, simulation_passed
    is populated by the loop so the evaluator can enforce this deterministically.
    """
    return _bool_env("AUTOFIX_REQUIRE_SIMULATION_FOR_LLM_TIER1", True)


def tier1_llm_max_changed_lines() -> int:
    """AUTOFIX_TIER1_LLM_MAX_CHANGED_LINES — default: 150.

    Maximum changed lines (excluding diff headers) for a Tier-1 LLM patch.
    Supports medium and large coordinated fixes that remain within this
    configured limit and pass all safety/simulation checks.
    Override via AUTOFIX_TIER1_LLM_MAX_CHANGED_LINES when a tighter limit
    is required for a specific deployment.
    """
    try:
        return max(1, int(os.getenv("AUTOFIX_TIER1_LLM_MAX_CHANGED_LINES", "150")))
    except ValueError:
        return 150


def tier1_llm_max_files() -> int:
    """AUTOFIX_TIER1_LLM_MAX_FILES — default: 5.

    Maximum number of files a bounded LLM patch may touch and still be
    eligible for Tier-1 promotion.  Supports coordinated multi-file fixes
    for a single threat when all safety checks pass.
    Set to 1 to revert to conservative single-file-only behaviour.
    """
    try:
        return max(1, int(os.getenv("AUTOFIX_TIER1_LLM_MAX_FILES", "5")))
    except ValueError:
        return 5


# ---------------------------------------------------------------------------
# V2 pipeline policy knobs  (added for AST-first patching upgrade)
# ---------------------------------------------------------------------------


def allow_bounded_llm_tier1() -> bool:
    """AUTOFIX_ALLOW_BOUNDED_LLM_TIER1 — default: follows enable_llm_tier1().

    Explicit switch to allow bounded LLM patches to reach Tier-1.
    Simulation must pass independently (controlled by require_simulation_for_llm).
    Aliases AUTOFIX_ENABLE_LLM_TIER1 for clarity in new code.
    """
    raw = os.getenv("AUTOFIX_ALLOW_BOUNDED_LLM_TIER1", "").strip()
    if raw:
        return _bool_env("AUTOFIX_ALLOW_BOUNDED_LLM_TIER1", False)
    return enable_llm_tier1()


def allow_hybrid_llm_tier1() -> bool:
    """AUTOFIX_ALLOW_HYBRID_LLM_TIER1 — default: follows enable_llm_tier1().

    When True (default), hybrid LLM patches may reach Tier-1 when all safety
    gates pass (simulation, validation, CI). Set to "0" to cap hybrid LLM at
    Tier-2 for conservative deployments.
    """
    raw = os.getenv("AUTOFIX_ALLOW_HYBRID_LLM_TIER1", "").strip()
    if raw:
        return _bool_env("AUTOFIX_ALLOW_HYBRID_LLM_TIER1", False)
    return enable_llm_tier1()


def require_simulation_for_llm() -> bool:
    """AUTOFIX_REQUIRE_SIMULATION_FOR_LLM — default: True.

    When True, all LLM-generated patches (bounded_llm and hybrid_llm) must
    pass the BehaviorPreservationValidator before tiering.  This is the
    unified gate that covers both Tier-1 and Tier-2 LLM patches.

    Aliases AUTOFIX_REQUIRE_SIMULATION_FOR_LLM_TIER1 with a broader name.
    """
    raw = os.getenv("AUTOFIX_REQUIRE_SIMULATION_FOR_LLM", "").strip()
    if raw:
        return _bool_env("AUTOFIX_REQUIRE_SIMULATION_FOR_LLM", True)
    return require_simulation_for_llm_tier1()


def auto_merge_enabled() -> bool:
    """AUTOFIX_AUTO_MERGE — default: True.

    Master switch for Tier-1 auto-merge.  When True (default), eligible
    Tier-1 patches are automatically merged once GitHub CI passes and all
    policy gates are satisfied.  Set to "0" to disable all auto-merging and
    require manual merge for every PR.
    """
    return _bool_env("AUTOFIX_AUTO_MERGE", True)


def require_ci_green_for_tier2_merge() -> bool:
    """AUTOFIX_REQUIRE_CI_GREEN_FOR_TIER2_MERGE — default: True.

    When True, Tier-2 "Approve & Merge" actions require CI to be green on
    the PR before the merge proceeds.  Disabling this allows merging even
    when CI is still running or has failed — use only in emergencies.
    """
    return _bool_env("AUTOFIX_REQUIRE_CI_GREEN_FOR_TIER2_MERGE", True)


def require_ci_for_automerge() -> bool:
    """AUTOFIX_REQUIRE_CI_FOR_AUTOMERGE — default: True.

    When True, Tier-1 auto-merges require CI to be green before the merge
    proceeds.  Tier-1 patches are held pending CI when this is enabled.
    Set to "0" to allow auto-merge without a CI pass (not recommended for
    production).
    """
    return _bool_env("AUTOFIX_REQUIRE_CI_FOR_AUTOMERGE", True)


def create_revert_pr() -> bool:
    """AUTOFIX_CREATE_REVERT_PR — default: True.

    When True, the revert action creates a new PR with the revert commit
    rather than directly pushing to the base branch.  This is safer as it
    allows review before the revert lands.
    """
    return _bool_env("AUTOFIX_CREATE_REVERT_PR", True)


def max_tier1_changed_lines() -> int:
    """AUTOFIX_MAX_TIER1_CHANGED_LINES — default: 150.

    General Tier-1 changed-line limit.  Applies to all patch sources.
    Tier-1 is allowed for safe, validated, behavior-preserving patches even
    when medium or large in size, as long as validation, simulation, CI, and
    safety checks pass with high confidence.
    Override via AUTOFIX_MAX_TIER1_CHANGED_LINES when a tighter limit is needed.
    Also aliased as AUTOFIX_TIER1_MAX_CHANGED_LINES for compatibility.
    """
    try:
        val = os.getenv("AUTOFIX_MAX_TIER1_CHANGED_LINES", "") or os.getenv("AUTOFIX_TIER1_MAX_CHANGED_LINES", "")
        if val.strip():
            return max(1, int(val.strip()))
    except ValueError:
        pass
    return tier1_llm_max_changed_lines()


def tier1_sim_override_max_changed_lines() -> int:
    """AUTOFIX_TIER1_SIM_OVERRIDE_MAX_LINES — default: 150.

    When an LLM patch exceeds max_tier1_changed_lines but simulation
    confidence is >= AUTOFIX_TIER1_SIM_OVERRIDE_CONFIDENCE (default 0.90),
    allow up to this many lines for Tier-1.  Provides an escape hatch for
    large patches that are robustly verified by simulation.
    """
    try:
        return max(1, int(os.getenv("AUTOFIX_TIER1_SIM_OVERRIDE_MAX_LINES", "150")))
    except ValueError:
        return 150


def tier1_sim_override_confidence() -> float:
    """AUTOFIX_TIER1_SIM_OVERRIDE_CONFIDENCE — default: 0.90.

    Minimum simulation confidence required to trigger the sim-override path
    that allows patches up to tier1_sim_override_max_changed_lines lines.
    """
    try:
        return max(0.0, min(1.0, float(os.getenv("AUTOFIX_TIER1_SIM_OVERRIDE_CONFIDENCE", "0.90"))))
    except ValueError:
        return 0.90


def repair_loop_v2_enabled() -> bool:
    """AUTOFIX_LLM_REPAIR_LOOP_V2 — default: True.

    When True, LLM stages use the two-agent repair loop v2 (PatchAgent +
    SimulationAgent).  Set to "0" to fall back to the legacy pipeline.
    """
    return _bool_env("AUTOFIX_LLM_REPAIR_LOOP_V2", True)


def max_tier1_files() -> int:
    """AUTOFIX_MAX_TIER1_FILES — default: 5.

    General Tier-1 file-count limit.  Applies to all patch sources.
    Tier-1 evaluation understands that one threat may require edits across
    multiple functions or related files.  Set AUTOFIX_MAX_TIER1_FILES=1 to
    revert to conservative single-file-only Tier-1 behaviour.
    Also aliased as AUTOFIX_TIER1_MAX_FILES for compatibility.
    """
    try:
        val = os.getenv("AUTOFIX_MAX_TIER1_FILES", "") or os.getenv("AUTOFIX_TIER1_MAX_FILES", "")
        if val.strip():
            return max(1, int(val.strip()))
    except ValueError:
        pass
    return tier1_llm_max_files()


def max_tier2_changed_lines() -> int:
    """AUTOFIX_TIER2_MAX_CHANGED_LINES — default: 300.

    Maximum changed lines for a Tier-2 patch.  Patches with more changed lines
    than this are routed to Tier 3 regardless of simulation result.
    Replaces the previously hardcoded 300-line ceiling in llm/tiering.py.
    """
    try:
        val = os.getenv("AUTOFIX_TIER2_MAX_CHANGED_LINES", "") or os.getenv("AUTOFIX_MAX_TIER2_CHANGED_LINES", "")
        if val.strip():
            return max(1, int(val.strip()))
    except ValueError:
        pass
    return 300


def max_tier2_files() -> int:
    """AUTOFIX_TIER2_MAX_FILES — default: 10.

    Maximum files touched for a Tier-2 patch.
    Replaces the previously hardcoded 5-file ceiling in llm/tiering.py.
    """
    try:
        val = os.getenv("AUTOFIX_TIER2_MAX_FILES", "") or os.getenv("AUTOFIX_MAX_TIER2_FILES", "")
        if val.strip():
            return max(1, int(val.strip()))
    except ValueError:
        pass
    return 10


def patch_pipeline_v2_enabled() -> bool:
    """AUTOFIX_PATCH_PIPELINE_V2 — default: True.

    Master switch for the new AST-first unified patch pipeline.  When False,
    the engine falls back to the original split _apply_codemod / _attempt_ai_patch
    path.  Default is True (new pipeline active).
    """
    return _bool_env("AUTOFIX_PATCH_PIPELINE_V2", True)


def downgrade_failed_ci_to_tier2() -> bool:
    """AUTOFIX_DOWNGRADE_FAILED_CI_TO_TIER2 — default: True.

    When True and a PR's CI checks report failure, the auto-merge is blocked
    and the finding is downgraded to Tier-2 (review-required) rather than
    left in an ambiguous TIER_1_PENDING_CI state.  Set to "0" to keep the
    finding as TIER_1_PENDING_CI even when CI fails.
    """
    return _bool_env("AUTOFIX_DOWNGRADE_FAILED_CI_TO_TIER2", True)


def use_repair_loop() -> bool:
    """AUTOFIX_USE_REPAIR_LOOP — default: True.

    When True, the engine uses the patch-generation → simulation → repair loop
    for findings that have no deterministic codemod match.  When False, it falls
    back to the legacy ``_attempt_ai_patch`` shortcut.  Requires an LLM gateway
    to be configured; if no gateway is available the repair loop is skipped
    regardless of this setting.
    """
    return _bool_env("AUTOFIX_USE_REPAIR_LOOP", True)


def repair_loop_max_attempts() -> int:
    """AUTOFIX_REPAIR_LOOP_MAX_ATTEMPTS — default: 2.

    Maximum number of patch-generation → simulation attempts in the repair
    loop before escalating to Tier-2 or Tier-3.  Minimum value is 1.
    """
    try:
        return max(1, int(os.getenv("AUTOFIX_REPAIR_LOOP_MAX_ATTEMPTS", "2")))
    except ValueError:
        return 2


def allow_large_patch_if_sim_strong() -> bool:
    """AUTOFIX_TIER1_ALLOW_LARGE_IF_SIM_STRONG — default: True.

    When True, patches exceeding max_tier1_changed_lines but within
    tier1_sim_override_max_changed_lines lines are still eligible for
    Tier-1 when simulation confidence >= tier1_sim_override_confidence.
    Set to "0" to enforce the hard 30-line limit regardless of simulation.
    """
    return _bool_env("AUTOFIX_TIER1_ALLOW_LARGE_IF_SIM_STRONG", True)
