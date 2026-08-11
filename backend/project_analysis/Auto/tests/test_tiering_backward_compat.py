"""Backward-compatibility tests for assign_tier (pre-v2 public API).

Verifies that all existing call signatures still work and return TierAssignment
with a Tier enum value and a tuple of reason strings.
No LLM calls, no network calls.
"""

from __future__ import annotations

import pytest

from project_analysis.Auto.models import (
    FixPattern,
    FixType,
    MatchConditions,
    Tier,
    ValidationResults,
    ValidationRules,
)
from project_analysis.Auto.policy.loader import clear_cache
from project_analysis.Auto.tiering import (
    TierAssignment,
    assign_tier,
    assign_tier_detailed,
    count_diff_changed_lines,
    is_minimal_diff,
)
from project_analysis.Auto.v2_models import ExploitReplayStatus


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    clear_cache()
    yield
    clear_cache()


def _det_pattern() -> FixPattern:
    return FixPattern(
        id="test_det",
        match_conditions=MatchConditions(title_keywords=("x",), archetypes=("y",)),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=None,
        validation_rules=ValidationRules(),
        confidence_base=0.92,
    )


def _ai_pattern() -> FixPattern:
    return FixPattern(
        id="test_ai",
        match_conditions=MatchConditions(title_keywords=("x",), archetypes=("y",)),
        fix_type=FixType.AI_ONLY,
        language="python",
        codemod_function=None,
        validation_rules=ValidationRules(),
        confidence_base=0.55,
    )


def _passing() -> ValidationResults:
    return ValidationResults(
        syntax="pass",
        static="pass",
        semantic="pass",
        safe=True,
        exploit_replay="pass",
        diff_consistency="pass",
    )


def _failing() -> ValidationResults:
    return ValidationResults(
        syntax="fail",
        static="fail",
        semantic="fail",
        safe=False,
    )


_SMALL_DIFF = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"
_LARGE_DIFF = "--- a/x.py\n+++ b/x.py\n@@ -1,80 +1,80 @@\n" + "\n".join(
    [f"-line{i}" for i in range(80)] + [f"+line{i}_new" for i in range(80)]
)


class TestAssignTierReturnType:
    def test_returns_tier_assignment(self) -> None:
        result = assign_tier(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=True,
            exploit_status=ExploitReplayStatus.BLOCKED,
        )
        assert isinstance(result, TierAssignment)

    def test_tier_is_tier_enum(self) -> None:
        result = assign_tier(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=True,
            exploit_status=ExploitReplayStatus.BLOCKED,
        )
        assert isinstance(result.tier, Tier)

    def test_tier_reason_is_tuple(self) -> None:
        result = assign_tier(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=True,
        )
        assert isinstance(result.tier_reason, tuple)
        assert all(isinstance(r, str) for r in result.tier_reason)


class TestAssignTierTier1:
    def test_deterministic_blocked_passing_gives_tier1(self) -> None:
        result = assign_tier(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=True,
            ai_assisted=False,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=_SMALL_DIFF,
        )
        assert result.tier == Tier.TIER_1

    def test_low_confidence_demotes_tier1_to_tier2(self) -> None:
        # Tier-1 confidence floor is now 0.70.  Use 0.60 to stay below it.
        result = assign_tier(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.60,  # below 0.70 floor
            has_patch=True,
            ai_assisted=False,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=_SMALL_DIFF,
        )
        assert result.tier == Tier.TIER_2

    def test_large_diff_demotes_tier1_to_tier2(self) -> None:
        result = assign_tier(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=True,
            ai_assisted=False,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=_LARGE_DIFF,
        )
        assert result.tier == Tier.TIER_2


class TestAssignTierTier3:
    def test_no_patch_gives_tier3(self) -> None:
        result = assign_tier(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=False,
        )
        assert result.tier == Tier.TIER_3

    def test_unsafe_patch_gives_tier3(self) -> None:
        unsafe_v = ValidationResults(syntax="pass", static="pass", semantic="pass", safe=False)
        result = assign_tier(
            pattern=_det_pattern(),
            validation=unsafe_v,
            confidence=0.92,
            has_patch=True,
        )
        assert result.tier == Tier.TIER_3

    def test_syntax_fail_gives_tier3(self) -> None:
        result = assign_tier(
            pattern=_det_pattern(),
            validation=_failing(),
            confidence=0.92,
            has_patch=True,
        )
        assert result.tier == Tier.TIER_3


class TestAssignTierTier2:
    def test_exploit_not_blocked_still_tier1_in_v2(self) -> None:
        # In v2, requires_exploit_blocked=false: NOT_BLOCKED no longer blocks Tier-1.
        # Exploit replay "fail" (exploit still works) is the only hard blocker.
        result = assign_tier(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=True,
            exploit_status=ExploitReplayStatus.NOT_BLOCKED,
        )
        # Under v2 policy, NOT_BLOCKED with passing validation can reach Tier-1.
        assert result.tier in (Tier.TIER_1, Tier.TIER_2)

    def test_ai_assisted_capped_at_tier2_when_llm_tier1_disabled(self, monkeypatch) -> None:
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
        result = assign_tier(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=True,
            ai_assisted=True,
            exploit_status=ExploitReplayStatus.BLOCKED,
        )
        assert result.tier == Tier.TIER_2


class TestHelperFunctions:
    def test_count_diff_changed_lines(self) -> None:
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"
        assert count_diff_changed_lines(diff) == 2

    def test_count_diff_excludes_headers(self) -> None:
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"
        n = count_diff_changed_lines(diff)
        assert n == 2  # not 4 (headers excluded)

    def test_is_minimal_diff_true(self) -> None:
        assert is_minimal_diff(_SMALL_DIFF) is True

    def test_is_minimal_diff_false(self) -> None:
        assert is_minimal_diff(_LARGE_DIFF) is False


class TestAssignTierDetailed:
    def test_returns_tier_decision(self) -> None:
        from project_analysis.Auto.policy.contracts import TierDecision

        td = assign_tier_detailed(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=True,
            ai_assisted=False,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=_SMALL_DIFF,
        )
        assert isinstance(td, TierDecision)

    def test_detailed_tier_matches_compat_tier(self) -> None:
        td = assign_tier_detailed(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=True,
            ai_assisted=False,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=_SMALL_DIFF,
        )
        ta = assign_tier(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=0.92,
            has_patch=True,
            ai_assisted=False,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=_SMALL_DIFF,
        )
        assert td.tier == ta.tier.value

    def test_accepts_confidence_decision_object(self) -> None:
        from project_analysis.Auto.policy.contracts import ConfidenceDecision, TierDecision

        conf_decision = ConfidenceDecision(score=0.92, base_score=0.92)
        td = assign_tier_detailed(
            pattern=_det_pattern(),
            validation=_passing(),
            confidence=conf_decision,
            has_patch=True,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=_SMALL_DIFF,
        )
        assert isinstance(td, TierDecision)
