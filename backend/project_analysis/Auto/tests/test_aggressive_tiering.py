"""Tests for AggressiveTiering: all 25 required test cases.

These tests verify the relaxed Tier-1 policy, automatic Tier-2 PR creation,
provisional Tier-1 CI gate, and backward compatibility guarantees introduced
by the AutoFix Aggressive Tiering refactor.

Test matrix
-----------
 1. Pure LLM + validation pass + CI pass   -> Tier 1 -> auto-merged
 2. Hybrid LLM + validation pass + CI pass -> Tier 1 -> auto-merged
 3. Regex patch + validation pass + CI pass -> Tier 1 -> auto-merged
 4. AST patch + validation pass + CI pass  -> Tier 1 -> auto-merged
 5. LLM + validation pass + CI fail        -> Tier 2 PR, not merged
 6. LLM + CI unavailable                   -> Tier 2 PR, not merged
 7. LLM + exploit_replay=not_run + CI pass -> Tier 1 allowed
 8. LLM + exploit_replay=fail              -> not Tier 1
 9. Static warning + CI pass               -> Tier 1 allowed
10. Syntax fail                            -> Tier 3 / no PR
11. Unsafe patch                           -> Tier 3 / no PR
12. Patch too large for Tier 1 but reviewable -> Tier 2 PR
13. Multi-file <=5 + CI pass               -> Tier 1
14. Multi-file >5 but <=15                 -> Tier 2 PR
15. Config/dep change + CI pass            -> Tier 1 allowed
16. Tier 2 never auto-merges (even if auto_merge=True)
17. Tier 1 does not auto-merge before CI pass (pending)
18. CI pending/timeout                     -> PR open, not merged
19. PR body has correct Tier 1 validation/CI summary
20. PR body has Tier 2 review checklist
21. Regression: deterministic patches still work
22. Regression: existing codemod flow
23. Idempotency: duplicate patch -> no duplicate PR
24. Branch conflict                        -> failure metadata
25. GitHub client unavailable              -> no crash, correct metadata
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _make_validation(
    syntax: str = "pass",
    static: str = "pass",
    semantic: str = "pass",
    safe: bool = True,
    exploit_replay_status: str | None = None,
    exploit_replay_passed: bool = True,
    all_required_passed: bool = True,
    diff_consistency_passed: bool = True,
    invariants_passed: bool = True,
    patch_safety_passed: bool = True,
):
    v = MagicMock()
    v.syntax = syntax
    v.static = static
    v.semantic = semantic
    v.safe = safe
    v.exploit_replay_status = exploit_replay_status
    v.exploit_replay_passed = exploit_replay_passed
    v.exploit_replay_confidence = None
    v.all_required_passed = all_required_passed
    v.diff_consistency_passed = diff_consistency_passed
    v.invariants_passed = invariants_passed
    v.patch_safety_passed = patch_safety_passed
    v.passed = all_required_passed and syntax == "pass" and static == "pass"
    # Evaluator uses .syntax_passed / .static_passed / .semantic_passed (bool).
    # "warning" is treated as non-failing for static checks.
    v.syntax_passed = syntax in ("pass", "warning")
    v.static_passed = static in ("pass", "warning")
    v.semantic_passed = semantic in ("pass", "warning")
    v.syntax_tool_unavailable = syntax == "tool_unavailable"
    return v


def _make_candidate(
    source: str = "llm",
    diff_changed_lines: int = 20,
    files_touched: int = 1,
    has_patch: bool = True,
    is_llm_generated: bool = True,
    is_bounded_llm: bool = False,
    severity: str = "high",
    base_pattern_confidence=None,
    metadata=None,
    simulation_passed: bool | None = None,
    exploit_status: str = "BLOCKED",
):
    c = MagicMock()
    c.source = source
    c.diff_changed_lines = diff_changed_lines
    c.files_touched = files_touched
    c.has_patch = has_patch
    c.is_llm_generated = is_llm_generated
    c.is_bounded_llm = is_bounded_llm
    c.severity = severity
    c.base_pattern_confidence = base_pattern_confidence
    # Build metadata with simulation data and exploit status automatically
    _meta = dict(metadata or {})
    if exploit_status:
        _meta.setdefault("exploit_status", exploit_status)
    if simulation_passed is True:
        _meta.setdefault("simulation_confidence", 0.85)
    c.metadata = _meta
    c.simulation_passed = simulation_passed
    return c


def _make_evidence(
    is_stub: bool = True,
    has_tests: bool = False,
    has_owner: bool = False,
    partial: bool = False,
    unhealthy_sources=None,
    recent_incidents: bool = False,
    is_hot_path: bool = False,
):
    e = MagicMock()
    e.is_stub = is_stub
    e.has_tests = has_tests
    e.has_owner = has_owner
    e.partial = partial
    e.unhealthy_sources = unhealthy_sources or []
    e.recent_incidents = recent_incidents
    e.is_hot_path = is_hot_path
    return e


def _make_confidence(score: float):
    c = MagicMock()
    c.score = score
    return c


# ---------------------------------------------------------------------------
# Evaluator imports
# ---------------------------------------------------------------------------

from project_analysis.Auto.policy.evaluator import assign_tier_v2, score_confidence_v2

# ---------------------------------------------------------------------------
# Test 1: Pure LLM + validation pass + CI pass -> Tier 1 -> auto-merged
# ---------------------------------------------------------------------------


def test_01_pure_llm_validation_pass_ci_pass_tier1():
    """Pure LLM patch that passes all validation should receive Tier-1."""
    candidate = _make_candidate(
        source="llm",
        diff_changed_lines=25,
        files_touched=2,
        simulation_passed=True,  # simulation must pass for LLM Tier-1
        exploit_status="BLOCKED",
    )
    validation = _make_validation(
        syntax="pass",
        static="pass",
        semantic="pass",
        safe=True,
        exploit_replay_status="not_run",
        exploit_replay_passed=True,
        all_required_passed=True,
    )
    evidence = _make_evidence()
    confidence = _make_confidence(0.85)

    with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
        with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
            with patch("project_analysis.Auto.policy.evaluator.require_simulation_for_llm", return_value=False):
                decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_1", f"Expected TIER_1, got {decision.tier}: {decision.reasons}"
    assert decision.ci_required_for_final is True


# ---------------------------------------------------------------------------
# Test 2: Hybrid LLM + validation pass + CI pass -> Tier 1
# ---------------------------------------------------------------------------


def test_02_hybrid_llm_validation_pass_ci_pass_tier1():
    candidate = _make_candidate(
        source="hybrid_llm",
        diff_changed_lines=25,
        files_touched=3,
        is_llm_generated=True,
        is_bounded_llm=False,
        simulation_passed=True,
        exploit_status="BLOCKED",
    )
    validation = _make_validation(all_required_passed=True, semantic="pass", exploit_replay_status="pass")
    evidence = _make_evidence()
    confidence = _make_confidence(0.85)

    with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
        with patch("project_analysis.Auto.policy.evaluator.allow_hybrid_llm_tier1", return_value=True):
            with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
                with patch("project_analysis.Auto.policy.evaluator.require_simulation_for_llm", return_value=False):
                    decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_1", f"Expected TIER_1, got {decision.tier}: {decision.reasons}"


# ---------------------------------------------------------------------------
# Test 3: Regex patch + validation pass + CI pass -> Tier 1
# ---------------------------------------------------------------------------


def test_03_regex_patch_tier1():
    candidate = _make_candidate(
        source="deterministic_regex",
        diff_changed_lines=30,
        files_touched=1,
        is_llm_generated=False,
        is_bounded_llm=False,
        exploit_status="BLOCKED",
    )
    validation = _make_validation(all_required_passed=True, exploit_replay_status="pass")
    evidence = _make_evidence()
    confidence = _make_confidence(0.80)

    with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
        decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_1", f"Expected TIER_1, got {decision.tier}: {decision.reasons}"


# ---------------------------------------------------------------------------
# Test 4: AST patch + validation pass + CI pass -> Tier 1
# ---------------------------------------------------------------------------


def test_04_ast_patch_tier1():
    candidate = _make_candidate(
        source="deterministic_ast",
        diff_changed_lines=20,
        files_touched=1,
        is_llm_generated=False,
        is_bounded_llm=False,
        exploit_status="BLOCKED",
    )
    validation = _make_validation(all_required_passed=True, exploit_replay_status="pass")
    evidence = _make_evidence()
    confidence = _make_confidence(0.85)

    with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
        decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_1", f"Expected TIER_1, got {decision.tier}: {decision.reasons}"


# ---------------------------------------------------------------------------
# Test 5: LLM + validation pass + CI fail -> Tier 2 PR opened, not merged
# ---------------------------------------------------------------------------


def test_05_llm_validation_pass_ci_fail_tier2():
    """When CI fails, auto-merge must be blocked."""
    from project_analysis.Auto.policy.evaluator import assign_tier_v2

    candidate = _make_candidate(source="llm", diff_changed_lines=40, files_touched=1)
    validation = _make_validation(all_required_passed=True)
    evidence = _make_evidence()
    confidence = _make_confidence(0.75)

    with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
        with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
            assign_tier_v2(candidate, validation, evidence, confidence)

    # Tier decision itself may be TIER_1 (provisional) — the CI check happens at engine level.
    # Here we test the engine's _compute_auto_merge_eligibility with ci_status="fail".

    engine = _make_mock_engine_for_auto_merge()
    eligible, blockers = engine._compute_auto_merge_eligibility(
        tier=_tier_1_mock(),
        validation=_passing_validation_results(),
        patch_source="llm",
        simulation_result=None,
        diff=_small_diff(),
        ci_status="fail",
    )
    assert not eligible
    assert any("ci_status_fail" in b for b in blockers), f"Expected ci blocker in {blockers}"


# ---------------------------------------------------------------------------
# Test 6: LLM + CI unavailable -> Tier 2 PR, not merged
# ---------------------------------------------------------------------------


def test_06_llm_ci_unavailable_tier2_pr_not_merged():
    engine = _make_mock_engine_for_auto_merge()
    eligible, blockers = engine._compute_auto_merge_eligibility(
        tier=_tier_1_mock(),
        validation=_passing_validation_results(),
        patch_source="llm",
        simulation_result=None,
        diff=_small_diff(),
        ci_status=None,  # unavailable
    )
    assert not eligible
    assert any("ci_status" in b for b in blockers), f"Expected ci blocker in {blockers}"


# ---------------------------------------------------------------------------
# Test 7: LLM + exploit_replay=not_run + CI pass -> Tier 1 allowed
# ---------------------------------------------------------------------------


def test_07_llm_exploit_replay_not_run_ci_pass_tier1():
    """exploit_replay=not_run should no longer block Tier-1 when simulation strongly passes."""
    # When simulation passes with high confidence, not_run exploit replay is allowed
    # (simulation acts as the primary safety gate in VFS/zero-probe mode).
    candidate = _make_candidate(
        source="llm",
        diff_changed_lines=25,
        files_touched=1,
        simulation_passed=True,  # simulation is the safety gate
        exploit_status="BLOCKED",
    )
    validation = _make_validation(
        all_required_passed=True,
        exploit_replay_status="not_run",
        exploit_replay_passed=True,
    )
    evidence = _make_evidence()
    confidence = _make_confidence(0.85)

    with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
        with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
            with patch("project_analysis.Auto.policy.evaluator.require_simulation_for_llm", return_value=False):
                decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_1", f"Expected TIER_1 (not_run allowed with sim pass), got {decision.tier}: {decision.reasons}"


# ---------------------------------------------------------------------------
# Test 8: LLM + exploit_replay=fail -> not Tier 1
# ---------------------------------------------------------------------------


def test_08_llm_exploit_replay_fail_blocks_tier1():
    """exploit_replay=fail must block Tier-1."""
    candidate = _make_candidate(source="llm", diff_changed_lines=30, files_touched=1)
    validation = _make_validation(
        all_required_passed=False,  # replay fail means not fully passed
        exploit_replay_status="fail",
        exploit_replay_passed=False,
    )
    evidence = _make_evidence()
    confidence = _make_confidence(0.80)

    with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
        decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier != "TIER_1", f"Expected not Tier-1 when exploit replay fails, got {decision.tier}"


# ---------------------------------------------------------------------------
# Test 9: Static warning + CI pass -> Tier 1 allowed
# ---------------------------------------------------------------------------


def test_09_static_warning_ci_pass_tier1_allowed():
    """Static 'warning' should not block Tier-1."""
    candidate = _make_candidate(
        source="llm",
        diff_changed_lines=25,
        files_touched=1,
        simulation_passed=True,
        exploit_status="BLOCKED",
    )
    validation = _make_validation(
        static="warning",  # warning, not fail
        all_required_passed=True,
        exploit_replay_status="pass",
    )
    evidence = _make_evidence()
    confidence = _make_confidence(0.85)

    with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
        with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
            with patch("project_analysis.Auto.policy.evaluator.require_simulation_for_llm", return_value=False):
                decision = assign_tier_v2(candidate, validation, evidence, confidence)

    # Static warning does NOT trigger the hard static fail gate (which is for "fail" only).
    assert decision.tier == "TIER_1", f"Expected TIER_1 with static warning, got {decision.tier}: {decision.reasons}"


# ---------------------------------------------------------------------------
# Test 10: Syntax fail -> Tier 3 / no PR
# ---------------------------------------------------------------------------


def test_10_syntax_fail_tier3():
    candidate = _make_candidate(source="llm", has_patch=True)
    validation = _make_validation(syntax="fail", all_required_passed=False)
    evidence = _make_evidence()
    confidence = _make_confidence(0.80)

    decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_3", f"Expected TIER_3 for syntax fail, got {decision.tier}"


# ---------------------------------------------------------------------------
# Test 11: Unsafe patch -> Tier 3 / no PR
# ---------------------------------------------------------------------------


def test_11_unsafe_patch_tier3():
    candidate = _make_candidate(source="llm", has_patch=True)
    validation = _make_validation(patch_safety_passed=False)
    evidence = _make_evidence()
    confidence = _make_confidence(0.80)

    decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_3", f"Expected TIER_3 for unsafe patch, got {decision.tier}"


# ---------------------------------------------------------------------------
# Test 12: Patch too large for Tier 1 but reviewable -> Tier 2 PR
# ---------------------------------------------------------------------------


def test_12_patch_too_large_for_tier1_reviewable_tier2():
    """150 lines > 100 (Tier-1 limit), but < 300 (Tier-2 limit) -> Tier 2."""
    candidate = _make_candidate(
        source="llm",
        diff_changed_lines=150,
        files_touched=2,
    )
    validation = _make_validation(all_required_passed=True)
    evidence = _make_evidence()
    confidence = _make_confidence(0.75)

    with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
        decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_2", f"Expected TIER_2 for oversized diff, got {decision.tier}"


# ---------------------------------------------------------------------------
# Test 13: Multi-file <=5 + CI pass -> Tier 1
# ---------------------------------------------------------------------------


def test_13_multi_file_le5_ci_pass_tier1():
    candidate = _make_candidate(
        source="llm",
        diff_changed_lines=25,
        files_touched=5,
        simulation_passed=True,
        exploit_status="BLOCKED",
    )
    validation = _make_validation(all_required_passed=True, exploit_replay_status="pass")
    evidence = _make_evidence()
    confidence = _make_confidence(0.85)

    with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
        with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
            with patch("project_analysis.Auto.policy.evaluator.require_simulation_for_llm", return_value=False):
                # Ensure the file limit policy allows 5 files regardless of env config
                with patch("project_analysis.Auto.policy.defaults.max_tier1_files", return_value=5):
                    decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_1", f"Expected TIER_1 for 5-file patch, got {decision.tier}: {decision.reasons}"


# ---------------------------------------------------------------------------
# Test 14: Multi-file >5 but <=15 -> Tier 2 PR
# ---------------------------------------------------------------------------


def test_14_multi_file_gt5_le15_tier2():
    candidate = _make_candidate(
        source="llm",
        diff_changed_lines=120,
        files_touched=8,
    )
    validation = _make_validation(all_required_passed=True)
    evidence = _make_evidence()
    confidence = _make_confidence(0.75)

    with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
        decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_2", f"Expected TIER_2 for 8-file patch, got {decision.tier}"


# ---------------------------------------------------------------------------
# Test 15: Config/dep change + CI pass -> Tier 1 allowed
# ---------------------------------------------------------------------------


def test_15_config_dep_change_ci_pass_tier1():
    """Config/dependency file changes are no longer blocked from Tier-1."""
    candidate = _make_candidate(
        source="llm",
        diff_changed_lines=30,
        files_touched=2,
        simulation_passed=True,
        exploit_status="BLOCKED",
        metadata={
            "touches_config": True,
            "touches_dependencies": True,
            "simulation_passed": True,
            "simulation_confidence": 0.85,
            "exploit_status": "BLOCKED",
        },
    )
    validation = _make_validation(all_required_passed=True, exploit_replay_status="pass")
    evidence = _make_evidence()
    confidence = _make_confidence(0.85)

    with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
        with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
            with patch("project_analysis.Auto.policy.evaluator.require_simulation_for_llm", return_value=False):
                decision = assign_tier_v2(candidate, validation, evidence, confidence)

    # Config/dep changes are allowed when validation passes (not blocked by evaluator).
    assert decision.tier == "TIER_1", (
        f"Expected TIER_1 for config/dep change with validation pass, got {decision.tier}: {decision.reasons}"
    )


# ---------------------------------------------------------------------------
# Test 16: Tier 2 never auto-merges even if auto_merge=True
# ---------------------------------------------------------------------------


def test_16_tier2_never_auto_merges():
    from project_analysis.Auto.models import Tier

    engine = _make_mock_engine_for_auto_merge(auto_merge=True)
    eligible, blockers = engine._compute_auto_merge_eligibility(
        tier=Tier.TIER_2,
        validation=_passing_validation_results(),
        patch_source="llm",
        simulation_result=None,
        diff=_small_diff(),
        ci_status="pass",  # even with CI pass
    )
    assert not eligible, "Tier 2 must never be auto-merge eligible"
    assert any("tier2" in b.lower() for b in blockers), f"Expected tier2 blocker, got {blockers}"


# ---------------------------------------------------------------------------
# Test 17: Tier 1 does not auto-merge before CI pass
# ---------------------------------------------------------------------------


def test_17_tier1_no_automerge_before_ci_pass():
    """Tier-1 with ci_status=None (not yet evaluated) must not auto-merge."""
    engine = _make_mock_engine_for_auto_merge(auto_merge=True)
    eligible, blockers = engine._compute_auto_merge_eligibility(
        tier=_tier_1_mock(),
        validation=_passing_validation_results(),
        patch_source="llm",
        simulation_result=None,
        diff=_small_diff(),
        ci_status=None,  # not yet evaluated
    )
    assert not eligible, "Tier-1 must not auto-merge before CI is evaluated"


# ---------------------------------------------------------------------------
# Test 18: CI pending/timeout leaves PR open, not merged
# ---------------------------------------------------------------------------


def test_18_ci_pending_pr_open_not_merged():
    engine = _make_mock_engine_for_auto_merge(auto_merge=True)
    eligible, blockers = engine._compute_auto_merge_eligibility(
        tier=_tier_1_mock(),
        validation=_passing_validation_results(),
        patch_source="llm",
        simulation_result=None,
        diff=_small_diff(),
        ci_status="pending",
    )
    assert not eligible, "Pending CI must not allow auto-merge"
    assert any("pending" in b.lower() for b in blockers), f"Expected pending blocker, got {blockers}"


# ---------------------------------------------------------------------------
# Test 19: PR body contains Tier 1 validation/CI summary
# ---------------------------------------------------------------------------


def test_19_tier1_llm_pr_body_contains_ci_gate():
    from project_analysis.Auto.applier.pr_creator import _build_pr_body
    from project_analysis.Auto.models import Tier

    body = _build_pr_body(
        finding_description="SQL injection in login endpoint",
        fix_explanation="Parameterise the query",
        validation_results={"syntax": "pass", "static": "pass", "safe": True},
        confidence=0.78,
        tier=Tier.TIER_1,
        patch_source="llm",
    )

    assert "CI" in body or "ci" in body.lower(), "Tier-1 LLM body must mention CI gate"
    assert "auto-merge" in body.lower(), "Tier-1 LLM body must mention auto-merge"
    assert "Disclosure" in body or "LLM" in body, "Tier-1 LLM body must disclose LLM usage"


# ---------------------------------------------------------------------------
# Test 20: PR body contains Tier 2 review checklist
# ---------------------------------------------------------------------------


def test_20_tier2_pr_body_contains_checklist():
    from project_analysis.Auto.applier.pr_creator import _build_pr_body
    from project_analysis.Auto.models import Tier

    body = _build_pr_body(
        finding_description="XSS in search input",
        fix_explanation="Sanitise output",
        validation_results={"syntax": "pass", "static": "warning", "safe": True},
        confidence=0.60,
        tier=Tier.TIER_2,
        patch_source="llm",
        tier_blockers=["confidence_below_tier1_threshold"],
    )

    assert "review" in body.lower(), "Tier-2 body must say review required"
    assert "checklist" in body.lower() or "[ ]" in body, "Tier-2 body must have a checklist"
    assert "not auto-merged" in body.lower() or "must not" in body.lower(), "Tier-2 body must say no auto-merge"


# ---------------------------------------------------------------------------
# Test 21: Regression — deterministic patches still work
# ---------------------------------------------------------------------------


def test_21_deterministic_patch_tier1_regression():
    candidate = _make_candidate(
        source="deterministic",
        diff_changed_lines=10,
        files_touched=1,
        is_llm_generated=False,
        is_bounded_llm=False,
    )
    validation = _make_validation(all_required_passed=True)
    evidence = _make_evidence()
    confidence = _make_confidence(0.88)

    with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
        decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_1", f"Deterministic patch must still get Tier-1, got {decision.tier}"


# ---------------------------------------------------------------------------
# Test 22: Regression — codemod flow
# ---------------------------------------------------------------------------


def test_22_codemod_patch_tier1_regression():
    candidate = _make_candidate(
        source="codemod",
        diff_changed_lines=8,
        files_touched=1,
        is_llm_generated=False,
        is_bounded_llm=False,
    )
    validation = _make_validation(all_required_passed=True)
    evidence = _make_evidence()
    confidence = _make_confidence(0.82)

    with patch("project_analysis.Auto.policy.evaluator.require_ci_for_automerge", return_value=True):
        decision = assign_tier_v2(candidate, validation, evidence, confidence)

    assert decision.tier == "TIER_1", f"Codemod patch must get Tier-1, got {decision.tier}"


# ---------------------------------------------------------------------------
# Test 23: Idempotency — duplicate patch -> no duplicate PR
# ---------------------------------------------------------------------------


def test_23_idempotency_no_duplicate_pr(tmp_path):
    """If the branch already has a PR, skip re-creation."""
    from project_analysis.Auto.applier.pr_creator import PRCreator

    mock_client = MagicMock()
    mock_pr_info = MagicMock()
    mock_pr_info.url = "https://github.com/org/repo/pull/42"
    mock_pr_info.number = 42
    mock_pr_info.head_sha = "abc123"
    mock_pr_info.created_new = False
    mock_client.find_open_pr.return_value = mock_pr_info

    creator = PRCreator(repo_root=tmp_path, github_client=mock_client)
    existing = creator.get_existing_pr_url("autofix/finding-123")

    assert existing == "https://github.com/org/repo/pull/42"
    mock_client.find_open_pr.assert_called_once()


# ---------------------------------------------------------------------------
# Test 24: Branch conflict -> failure metadata
# ---------------------------------------------------------------------------


def test_24_branch_conflict_failure_metadata(tmp_path):
    """Branch creation failure should return a clean failure metadata dict."""
    from project_analysis.Auto.applier.pr_creator import PRCreator

    mock_client = MagicMock()
    mock_client.base_branch = "main"
    mock_client.find_open_pr.return_value = None
    mock_client.create_or_get_pr.side_effect = Exception("branch already exists")
    mock_client.create_or_get_pr.__name__ = "create_or_get_pr"

    creator = PRCreator(repo_root=tmp_path, github_client=mock_client)
    result = creator.create_pr(
        branch_name="autofix/finding-123",
        finding_title="Test finding",
        finding_description="desc",
        fix_explanation="fix",
        validation_results={"syntax": "pass"},
        confidence=0.75,
    )

    assert not result.success
    assert result.error is not None


# ---------------------------------------------------------------------------
# Test 25: GitHub client unavailable -> no crash, correct metadata
# ---------------------------------------------------------------------------


def test_25_no_github_client_no_crash(tmp_path):
    """PRCreator with no client must return a clean failure result, not crash."""
    from project_analysis.Auto.applier.pr_creator import PRCreator

    creator = PRCreator(repo_root=tmp_path, github_client=None)
    result = creator.create_pr(
        branch_name="autofix/finding-abc",
        finding_title="No GH client test",
        finding_description="desc",
        fix_explanation="fix",
        validation_results={"syntax": "pass"},
        confidence=0.75,
    )

    assert not result.success
    assert result.error == "no_github_client"


# ---------------------------------------------------------------------------
# Helpers for engine tests
# ---------------------------------------------------------------------------


def _make_mock_engine_for_auto_merge(auto_merge: bool = True):
    """Return a minimal mock that has the real _compute_auto_merge_eligibility."""
    from project_analysis.Auto.engine import AutoFixEngine

    engine = object.__new__(AutoFixEngine)
    engine._auto_merge = auto_merge
    engine._github_client = MagicMock()  # present so that gate doesn't block
    return engine


def _passing_validation_results():
    v = MagicMock()
    v.syntax = "pass"
    v.static = "pass"
    v.semantic = "pass"
    v.safe = True
    v.passed = True
    return v


def _small_diff() -> str:
    lines = ["--- a/src/foo.py\n", "+++ b/src/foo.py\n"]
    for i in range(10):
        lines.append(f"-old_line_{i}\n")
        lines.append(f"+new_line_{i}\n")
    return "".join(lines)


def _tier_1_mock():
    from project_analysis.Auto.models import Tier

    return Tier.TIER_1


# ---------------------------------------------------------------------------
# LLM tiering classifier tests
# ---------------------------------------------------------------------------


class TestLLMPatchTierClassifier:
    """Unit tests for the LLMPatchTierClassifier."""

    def setup_method(self):
        from project_analysis.Auto.llm.tiering import LLMPatchTierClassifier

        self.classifier = LLMPatchTierClassifier()

    def _make_patch(self, diff_lines: int = 20, files: int = 1) -> dict:
        diff_parts = ["--- a/foo.py\n+++ b/foo.py\n"]
        for i in range(diff_lines // 2):
            diff_parts.append(f"-old_{i}\n")
            diff_parts.append(f"+new_{i}\n")
        return {
            "diff": "".join(diff_parts),
            "confidence": 0.75,
        }

    def test_all_pass_tier1(self):
        with patch("project_analysis.Auto.llm.tiering.enable_llm_tier1", return_value=True):
            with patch("project_analysis.Auto.llm.tiering.require_simulation_for_llm", return_value=False):
                decision = self.classifier.classify(
                    patch=self._make_patch(20, 1),
                    finding={"title": "test"},
                    validation_result=None,
                    simulation_result=None,
                    patch_source="llm",
                )
        assert decision.allowed_tier == "TIER_1"

    def test_syntax_fail_tier3(self):
        val = MagicMock()
        val.syntax = "fail"
        decision = self.classifier.classify(
            patch=self._make_patch(40, 1),
            finding={"title": "test"},
            validation_result=val,
            simulation_result=None,
            patch_source="llm",
        )
        assert decision.allowed_tier == "TIER_3"

    def test_large_patch_tier2(self):
        with patch("project_analysis.Auto.llm.tiering.enable_llm_tier1", return_value=True):
            with patch("project_analysis.Auto.llm.tiering.require_simulation_for_llm", return_value=False):
                with patch("project_analysis.Auto.llm.tiering.max_tier1_changed_lines", return_value=100):
                    decision = self.classifier.classify(
                        patch=self._make_patch(250, 1),  # > 100 limit
                        finding={"title": "test"},
                        validation_result=None,
                        simulation_result=None,
                        patch_source="llm",
                    )
        assert decision.allowed_tier == "TIER_2"

    def test_llm_tier1_disabled_gives_tier2(self):
        with patch("project_analysis.Auto.llm.tiering.enable_llm_tier1", return_value=False):
            decision = self.classifier.classify(
                patch=self._make_patch(20, 1),
                finding={"title": "test"},
                validation_result=None,
                simulation_result=None,
                patch_source="llm",
            )
        assert decision.allowed_tier == "TIER_2"

    def test_deterministic_always_tier1_regardless(self):
        with patch("project_analysis.Auto.llm.tiering.require_simulation_for_llm", return_value=True):
            decision = self.classifier.classify(
                patch=self._make_patch(20, 1),
                finding={"title": "test"},
                validation_result=None,
                simulation_result=None,
                patch_source="deterministic",
            )
        assert decision.allowed_tier == "TIER_1"

    def test_agentic_llm_can_reach_tier1(self):
        with patch("project_analysis.Auto.llm.tiering.enable_llm_tier1", return_value=True):
            with patch("project_analysis.Auto.llm.tiering.require_simulation_for_llm", return_value=False):
                decision = self.classifier.classify(
                    patch=self._make_patch(30, 1),
                    finding={"title": "test"},
                    validation_result=None,
                    simulation_result=None,
                    patch_source="agentic_llm",
                )
        assert decision.allowed_tier == "TIER_1"

    def test_tier3_for_huge_patch(self):
        with patch("project_analysis.Auto.llm.tiering.enable_llm_tier1", return_value=True):
            with patch("project_analysis.Auto.llm.tiering.require_simulation_for_llm", return_value=False):
                decision = self.classifier.classify(
                    patch=self._make_patch(600, 1),  # > 500 Tier-3 limit
                    finding={"title": "test"},
                    validation_result=None,
                    simulation_result=None,
                    patch_source="llm",
                )
        assert decision.allowed_tier == "TIER_3"


# ---------------------------------------------------------------------------
# Confidence scoring tests
# ---------------------------------------------------------------------------


class TestConfidenceScoring:
    """Verify that LLM penalties no longer structurally cap Tier-1."""

    def _make_ev(self):
        return _make_evidence(is_stub=True)

    def test_llm_source_can_reach_tier1_floor(self):
        candidate = _make_candidate(
            source="llm",
            base_pattern_confidence=0.78,
            diff_changed_lines=40,
        )
        validation = _make_validation(
            all_required_passed=True,
            exploit_replay_status="not_run",
        )
        result = score_confidence_v2(candidate, validation, self._make_ev())
        # After ai_penalty=-0.06: 0.78 - 0.06 + 0.08 (all_passed_bonus) = 0.80 >= 0.70
        assert result.score >= 0.70, f"LLM score {result.score} should be >= Tier-1 floor 0.70"

    def test_hybrid_llm_can_reach_tier1_floor(self):
        # Keep diff below the large_min_lines threshold (50) to avoid the
        # large_diff_penalty and demonstrate that hybrid_llm CAN reach Tier-1 floor.
        candidate = _make_candidate(
            source="hybrid_llm",
            base_pattern_confidence=0.73,
            diff_changed_lines=40,
            is_bounded_llm=False,
        )
        validation = _make_validation(all_required_passed=True)
        result = score_confidence_v2(candidate, validation, self._make_ev())
        assert result.score >= 0.70, f"Hybrid LLM score {result.score} should be >= 0.70"

    def test_bounded_llm_reduced_penalty(self):
        candidate = _make_candidate(
            source="bounded_llm",
            base_pattern_confidence=0.78,
            diff_changed_lines=15,
            is_bounded_llm=True,
        )
        validation = _make_validation(all_required_passed=True)
        result = score_confidence_v2(candidate, validation, self._make_ev())
        # Penalty is -0.03 (was -0.06), plus small_diff_bonus +0.05, all_passed +0.08
        # => 0.78 - 0.03 + 0.05 + 0.08 = 0.88
        assert result.score >= 0.70

    def test_unknown_source_still_capped(self):
        candidate = _make_candidate(
            source="unknown",
            base_pattern_confidence=0.95,
            is_llm_generated=False,
            is_bounded_llm=False,
        )
        validation = _make_validation(all_required_passed=True)
        result = score_confidence_v2(candidate, validation, self._make_ev())
        assert result.score <= 0.70, f"Unknown source must still be capped, got {result.score}"
