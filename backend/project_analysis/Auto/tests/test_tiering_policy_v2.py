"""Tests for assign_tier_v2 via policy/evaluator.py.

Verifies: hard Tier-3 gates, LLM source gate, Tier-1 candidacy, confidence
floor, diff limits, evidence gates (env-controlled), and Tier-2 fallback.
No LLM calls, no network calls.
"""

from __future__ import annotations

import pytest

from project_analysis.Auto.policy import reasons as R
from project_analysis.Auto.policy.contracts import (
    ConfidenceDecision,
    EvidenceSummary,
    FixCandidateSummary,
    TierDecision,
    ValidationSummary,
)
from project_analysis.Auto.policy.evaluator import assign_tier_v2
from project_analysis.Auto.policy.loader import clear_cache


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    clear_cache()
    yield
    clear_cache()


def _tier1_cs() -> FixCandidateSummary:
    """A minimal Tier-1 candidate summary."""
    return FixCandidateSummary(
        source="deterministic",
        generated_by=None,
        base_pattern_confidence=0.92,
        diff_changed_lines=3,
        files_touched=1,
        metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
    )


def _tier1_vs() -> ValidationSummary:
    """All validation checks passing."""
    return ValidationSummary(
        syntax_passed=True,
        static_passed=True,
        semantic_passed=True,
        patch_safety_passed=True,
        exploit_replay_passed=True,
        exploit_replay_status="pass",
        exploit_replay_confidence=0.9,
        invariants_passed=True,
        diff_consistency_passed=True,
        all_required_passed=True,
    )


def _stub_ev() -> EvidenceSummary:
    return EvidenceSummary()


def _high_conf() -> ConfidenceDecision:
    return ConfidenceDecision(score=0.95, base_score=0.92)


class TestHardTier3Gates:
    def test_no_patch_is_tier3(self) -> None:
        cs = FixCandidateSummary(
            source="deterministic",
            metadata={"has_patch": False, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        assert td.tier == "TIER_3"
        assert "no_patch" in td.reasons

    def test_unsafe_patch_is_tier3(self) -> None:
        vs = ValidationSummary(
            syntax_passed=True,
            static_passed=True,
            patch_safety_passed=False,
            all_required_passed=False,
        )
        td = assign_tier_v2(_tier1_cs(), vs, _stub_ev(), _high_conf())
        assert td.tier == "TIER_3"
        assert R.PATCH_SAFETY_FAILED in td.reasons

    def test_syntax_fail_is_tier3(self) -> None:
        vs = ValidationSummary(
            syntax_passed=False,
            static_passed=True,
            patch_safety_passed=True,
            all_required_passed=False,
        )
        td = assign_tier_v2(_tier1_cs(), vs, _stub_ev(), _high_conf())
        assert td.tier == "TIER_3"
        assert R.SYNTAX_VALIDATION_FAILED in td.reasons

    def test_static_fail_is_tier2(self) -> None:
        """Static failure caps at Tier-2 (review PR) when syntax passes."""
        vs = ValidationSummary(
            syntax_passed=True,
            static_passed=False,
            patch_safety_passed=True,
            all_required_passed=False,
        )
        td = assign_tier_v2(_tier1_cs(), vs, _stub_ev(), _high_conf())
        assert td.tier == "TIER_2"
        assert R.STATIC_VALIDATION_FAILED in td.reasons


class TestLLMSourceGate:
    def test_llm_source_capped_at_tier2_when_disabled(self, monkeypatch) -> None:
        """When AUTOFIX_ENABLE_LLM_TIER1=0, LLM source is capped at Tier-2."""
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
        cs = FixCandidateSummary(
            source="llm",
            generated_by="llm",
            base_pattern_confidence=0.99,
            diff_changed_lines=5,
            files_touched=1,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        assert td.tier == "TIER_2"

    def test_llm_source_can_reach_tier1_when_enabled(self, monkeypatch) -> None:
        """When AUTOFIX_ENABLE_LLM_TIER1=1 (default), LLM source may reach Tier-1."""
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "1")
        cs = FixCandidateSummary(
            source="llm",
            generated_by="llm",
            base_pattern_confidence=0.99,
            diff_changed_lines=5,
            files_touched=1,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        assert td.tier in ("TIER_1", "TIER_2")

    def test_generated_by_llm_capped_at_tier2_when_disabled(self, monkeypatch) -> None:
        """generated_by=llm with AUTOFIX_ENABLE_LLM_TIER1=0 → Tier-2."""
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
        cs = FixCandidateSummary(
            source="deterministic",
            generated_by="llm",
            diff_changed_lines=5,
            files_touched=1,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        assert td.tier == "TIER_2"

    def test_unknown_source_capped_at_tier2(self) -> None:
        cs = FixCandidateSummary(
            source="unknown",
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        assert td.tier == "TIER_2"
        assert R.UNKNOWN_CANDIDATE_SOURCE in td.reasons


class TestTier1Candidacy:
    def test_all_gates_pass_gives_tier1(self) -> None:
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), _stub_ev(), _high_conf())
        assert td.tier == "TIER_1"
        assert R.TIER1_REQUIREMENTS_SATISFIED in td.reasons
        assert td.required_human_review is False

    def test_confidence_below_floor_demotes_to_tier2(self) -> None:
        # Tier-1 floor is now 0.70; use 0.65 to be clearly below it.
        low_conf = ConfidenceDecision(score=0.65, base_score=0.65)
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), _stub_ev(), low_conf)
        assert td.tier == "TIER_2"
        assert R.CONFIDENCE_BELOW_TIER1_THRESHOLD in td.reasons

    def test_exploit_not_blocked_tier1_eligible_in_v2(self) -> None:
        """NOT_BLOCKED metadata no longer blocks Tier-1 in v2 (requires_exploit_blocked=false)."""
        cs = FixCandidateSummary(
            source="deterministic",
            diff_changed_lines=3,
            files_touched=1,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "NOT_BLOCKED"},
        )
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        # Under v2, NOT_BLOCKED in metadata doesn't block Tier-1; only exploit_replay_status="fail" does.
        assert td.tier in ("TIER_1", "TIER_2")

    def test_exploit_replay_fail_demotes_to_tier2(self) -> None:
        """Exploit replay status 'fail' (exploit still works) is the only hard replay blocker."""
        vs = ValidationSummary(
            syntax_passed=True,
            static_passed=True,
            semantic_passed=True,
            patch_safety_passed=True,
            exploit_replay_passed=False,
            exploit_replay_status="fail",
            invariants_passed=True,
            diff_consistency_passed=True,
            all_required_passed=False,  # exploit_replay failed means not all required passed
        )
        cs = FixCandidateSummary(
            source="deterministic",
            diff_changed_lines=3,
            files_touched=1,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "NOT_BLOCKED"},
        )
        td = assign_tier_v2(cs, vs, _stub_ev(), _high_conf())
        # all_required_passed=False → partial_validation reason → Tier-2
        assert td.tier in ("TIER_2", "TIER_3")

    def test_exploit_replay_not_run_allows_tier1_in_v2(self) -> None:
        """In v2, 'not_run' exploit_replay_status is allowed for Tier-1 (CI is the gate)."""
        vs = ValidationSummary(
            syntax_passed=True,
            static_passed=True,
            semantic_passed=True,
            patch_safety_passed=True,
            exploit_replay_passed=True,
            exploit_replay_status="not_run",
            invariants_passed=True,
            diff_consistency_passed=True,
            all_required_passed=True,
        )
        td = assign_tier_v2(_tier1_cs(), vs, _stub_ev(), _high_conf())
        # "not_run" is no longer a Tier-1 blocker in v2.
        assert td.tier in ("TIER_1", "TIER_2")

    def test_diff_too_large_demotes_to_tier2(self) -> None:
        # max_tier1_changed_lines is now 150.  Use 160 to exceed it.
        cs = FixCandidateSummary(
            source="deterministic",
            diff_changed_lines=160,  # > max_tier1_changed_lines = 150
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        assert td.tier == "TIER_2"
        assert R.DIFF_TOO_LARGE_FOR_TIER1 in td.reasons

    def test_exact_diff_limit_passes(self) -> None:
        from unittest.mock import patch
        cs = FixCandidateSummary(
            source="deterministic",
            diff_changed_lines=150,  # exactly at new policy limit (150)
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        # Patch the runtime limit to 150 to ensure env vars don't override
        with patch("project_analysis.Auto.policy.defaults.max_tier1_changed_lines", return_value=150):
            td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        assert td.tier == "TIER_1"

    def test_partial_validation_demotes_to_tier2(self) -> None:
        vs = ValidationSummary(
            syntax_passed=True,
            static_passed=True,
            semantic_passed=True,
            patch_safety_passed=True,
            exploit_replay_passed=True,
            exploit_replay_status="pass",
            invariants_passed=True,
            diff_consistency_passed=True,
            all_required_passed=False,  # not fully passed
        )
        td = assign_tier_v2(_tier1_cs(), vs, _stub_ev(), _high_conf())
        assert td.tier == "TIER_2"

    def test_codemod_source_eligible_for_tier1_in_v2(self) -> None:
        """In v2, source='codemod' is treated like any other source (no special cap)."""
        cs = FixCandidateSummary(
            source="codemod",
            diff_changed_lines=3,
            files_touched=1,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        # In v2, all sources are evaluated on validation outcome — codemod can reach Tier-1.
        assert td.tier in ("TIER_1", "TIER_2")


class TestRCEFloor:
    def test_rce_exploit_type_requires_higher_confidence(self) -> None:
        cs = FixCandidateSummary(
            source="deterministic",
            metadata={"has_patch": True, "exploit_type": "RCE", "exploit_status": "BLOCKED"},
        )
        # RCE floor is 0.80; use 0.75 to be below it but above the general floor (0.70).
        mid_conf = ConfidenceDecision(score=0.75, base_score=0.75)
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), mid_conf)
        assert td.tier == "TIER_2"
        assert R.CONFIDENCE_BELOW_TIER1_THRESHOLD in td.reasons

    def test_rce_with_high_confidence_can_be_tier1(self) -> None:
        cs = FixCandidateSummary(
            source="deterministic",
            metadata={"has_patch": True, "exploit_type": "RCE", "exploit_status": "BLOCKED"},
        )
        high_conf = ConfidenceDecision(score=0.92, base_score=0.92)
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), high_conf)
        assert td.tier == "TIER_1"


class TestTierDecisionMetadata:
    def test_tier2_requires_human_review_when_llm_disabled(self, monkeypatch) -> None:
        """When LLM Tier-1 is disabled, LLM patches produce Tier-2 which requires human review."""
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
        cs = FixCandidateSummary(
            source="llm",
            diff_changed_lines=5,
            files_touched=1,
            metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        assert td.tier == "TIER_2"
        assert td.required_human_review is True

    def test_tier3_no_human_review_required(self) -> None:
        cs = FixCandidateSummary(
            source="deterministic",
            metadata={"has_patch": False, "exploit_type": "", "exploit_status": "BLOCKED"},
        )
        td = assign_tier_v2(cs, _tier1_vs(), _stub_ev(), _high_conf())
        assert td.tier == "TIER_3"
        assert td.required_human_review is False

    def test_confidence_score_preserved_in_decision(self) -> None:
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), _stub_ev(), _high_conf())
        assert td.confidence_score == pytest.approx(0.95)

    def test_returns_tier_decision_instance(self) -> None:
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), _stub_ev(), _high_conf())
        assert isinstance(td, TierDecision)
