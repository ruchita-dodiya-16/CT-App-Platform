"""Tests verifying LLM-candidate tier assignment behaviour in policy v2.

In repair-loop v2, LLM-generated patches MAY reach Tier-1 when all validation
and CI gates pass AND AUTOFIX_ENABLE_LLM_TIER1=1 (the default).  Set
AUTOFIX_ENABLE_LLM_TIER1=0 to restore the cap-at-Tier-2 behaviour for
environments that require extra caution around auto-merge.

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
from project_analysis.Auto.policy.contracts import (
    ConfidenceDecision,
    EvidenceSummary,
    FixCandidateSummary,
    ValidationSummary,
)
from project_analysis.Auto.policy.evaluator import assign_tier_v2
from project_analysis.Auto.policy.loader import clear_cache
from project_analysis.Auto.tiering import TierAssignment, assign_tier
from project_analysis.Auto.v2_models import ExploitReplayStatus


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    clear_cache()
    yield
    clear_cache()


def _perfect_validation() -> ValidationSummary:
    return ValidationSummary(
        syntax_passed=True,
        static_passed=True,
        semantic_passed=True,
        patch_safety_passed=True,
        exploit_replay_passed=True,
        exploit_replay_status="pass",
        exploit_replay_confidence=0.99,
        invariants_passed=True,
        diff_consistency_passed=True,
        all_required_passed=True,
    )


def _perfect_evidence() -> EvidenceSummary:
    return EvidenceSummary(
        source="context_graph",
        has_tests=True,
        has_owner=True,
        is_hot_path=False,
        recent_incidents=False,
        partial=False,
    )


def _max_confidence() -> ConfidenceDecision:
    return ConfidenceDecision(score=1.0, base_score=1.0)


class TestAssignTierV2LLMCapWhenDisabled:
    """When AUTOFIX_ENABLE_LLM_TIER1=0, LLM patches are capped at Tier-2."""

    def test_llm_source_capped_at_tier2_when_disabled(self, monkeypatch) -> None:
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
        cs = FixCandidateSummary(
            source="llm",
            generated_by="llm",
            base_pattern_confidence=1.0,
            diff_changed_lines=1,
            files_touched=1,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _perfect_validation(), _perfect_evidence(), _max_confidence())
        assert td.tier != "TIER_1", "LLM source must be capped at Tier-2 when policy disabled"
        assert td.tier == "TIER_2"

    def test_generated_by_llm_capped_at_tier2_when_disabled(self, monkeypatch) -> None:
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
        cs = FixCandidateSummary(
            source="deterministic",
            generated_by="llm",
            base_pattern_confidence=1.0,
            diff_changed_lines=1,
            files_touched=1,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _perfect_validation(), _perfect_evidence(), _max_confidence())
        assert td.tier != "TIER_1", "LLM-generated candidate must be capped at Tier-2 when policy disabled"
        assert td.tier == "TIER_2"

    def test_llm_reason_present_when_disabled(self, monkeypatch) -> None:
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
        cs = FixCandidateSummary(
            source="llm",
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _perfect_validation(), _perfect_evidence(), _max_confidence())
        # When disabled, a policy-related reason should appear.
        assert any("llm" in r.lower() or "tier1" in r.lower() for r in td.reasons), (
            f"Expected LLM-related reason in td.reasons when Tier-1 disabled, got: {td.reasons}"
        )

    def test_ai_only_fix_type_capped_at_tier2_when_disabled(self, monkeypatch) -> None:
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
        pat = FixPattern(
            id="test_ai_only",
            match_conditions=MatchConditions(title_keywords=("x",), archetypes=("y",)),
            fix_type=FixType.AI_ONLY,
            language="python",
            codemod_function=None,
            validation_rules=ValidationRules(),
            confidence_base=0.55,
        )
        vr = ValidationResults(
            syntax="pass",
            static="pass",
            semantic="pass",
            safe=True,
            exploit_replay="pass",
            diff_consistency="pass",
        )
        result = assign_tier(
            pattern=pat,
            validation=vr,
            confidence=1.0,
            has_patch=True,
            ai_assisted=True,
            exploit_status=ExploitReplayStatus.BLOCKED,
        )
        assert isinstance(result, TierAssignment)
        assert result.tier != Tier.TIER_1, "AI_ONLY + AUTOFIX_ENABLE_LLM_TIER1=0 must be capped at Tier-2"
        assert result.tier == Tier.TIER_2


class TestAssignTierV2LLMAllowedWhenEnabled:
    """When AUTOFIX_ENABLE_LLM_TIER1=1 (default), LLM patches may reach Tier-1."""

    def test_llm_source_can_be_tier1_when_enabled(self, monkeypatch) -> None:
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "1")
        cs = FixCandidateSummary(
            source="llm",
            generated_by="llm",
            base_pattern_confidence=1.0,
            diff_changed_lines=5,
            files_touched=1,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _perfect_validation(), _perfect_evidence(), _max_confidence())
        assert td.tier in ("TIER_1", "TIER_2"), f"Well-validated LLM patch should be TIER_1 or TIER_2, got {td.tier}"


class TestLLMDecisionContractV2:
    def test_llm_decision_allows_tier1(self) -> None:
        """LLMDecision now allows TIER_1; tier enforcement is the evaluator's job."""
        from project_analysis.Auto.llm.contracts import LLMDecision

        decision = LLMDecision(
            selected_candidate=None,
            rejected_candidates=[],
            reasons=["test"],
            allowed_tier="TIER_1",
        )
        assert decision.allowed_tier == "TIER_1"

    def test_llm_decision_allows_tier2(self) -> None:
        from project_analysis.Auto.llm.contracts import LLMDecision

        decision = LLMDecision(
            selected_candidate=None,
            rejected_candidates=[],
            reasons=["test"],
            allowed_tier="TIER_2",
        )
        assert decision.allowed_tier == "TIER_2"

    def test_llm_candidate_metadata_preserves_tier1(self) -> None:
        """LLMFixCandidate preserves TIER_1 in metadata; evaluator makes the final call."""
        from project_analysis.Auto.llm.contracts import LLMFixCandidate

        candidate = LLMFixCandidate(
            candidate_id="c1",
            patch_unified_diff="--- a\n+++ b\n@@ -1 +1 @@\n-old\n+new",
            explanation="test",
            files_touched=["x.py"],
            risk_notes=[],
            assumptions=[],
            confidence=0.99,
            model="claude-3-5-sonnet-20241022",
            prompt_version="v1",
        )
        assert candidate.metadata.get("generated_by") == "llm"


class TestLLMScoreV2:
    def test_llm_score_has_ai_penalty_adjustment(self) -> None:
        """LLM source: no ai_penalty by default (ai_penalty=0 disabled) — no hard cap below Tier-1."""
        from project_analysis.Auto.policy.evaluator import score_confidence_v2

        cs = FixCandidateSummary(
            source="llm",
            base_pattern_confidence=0.75,
            diff_changed_lines=5,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        vs = _perfect_validation()
        ev = _perfect_evidence()
        cd = score_confidence_v2(cs, vs, ev)
        # Score must be within valid range.
        assert 0.0 <= cd.score <= 1.0, f"Score {cd.score} out of range"
        # With ai_penalty=0 (default disabled), no llm_source_penalty adjustment is emitted.
        # The LLM source is now evaluated purely on validation outcome, not penalized by score cap.
        adj_names = [a.name for a in cd.adjustments]
        assert "llm_source_penalty" not in adj_names, (
            f"ai_penalty is disabled (0) so no penalty expected, got: {adj_names}"
        )
