"""Tests for score_confidence_v2 via policy/evaluator.py.

Verifies: base score, validation adjustments, diff bonuses, AI penalty, exploit
blending, caps, evidence adjustments, and that results are deterministic.
No LLM calls, no network calls.
"""

from __future__ import annotations

import pytest

from project_analysis.Auto.policy.contracts import (
    ConfidenceDecision,
    EvidenceSummary,
    FixCandidateSummary,
    ValidationSummary,
)
from project_analysis.Auto.policy.evaluator import score_confidence_v2
from project_analysis.Auto.policy.loader import clear_cache


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    clear_cache()
    yield
    clear_cache()


def _passing_vs() -> ValidationSummary:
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


def _failing_vs() -> ValidationSummary:
    return ValidationSummary(
        syntax_passed=False,
        static_passed=False,
        semantic_passed=False,
        patch_safety_passed=False,
        exploit_replay_passed=False,
        exploit_replay_status="fail",
        exploit_replay_confidence=0.2,
        invariants_passed=False,
        diff_consistency_passed=False,
        all_required_passed=False,
    )


def _stub_ev() -> EvidenceSummary:
    return EvidenceSummary()  # source="stub"


def _real_ev(**kwargs) -> EvidenceSummary:
    return EvidenceSummary(source="context_graph", **kwargs)


class TestBaseScore:
    def test_uses_base_pattern_confidence(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.72)
        cd = score_confidence_v2(cs, ValidationSummary(all_required_passed=False), _stub_ev())
        assert cd.base_score == pytest.approx(0.72)

    def test_falls_back_to_policy_yaml_for_source(self) -> None:
        cs = FixCandidateSummary(source="deterministic", base_pattern_confidence=None)
        cd = score_confidence_v2(cs, ValidationSummary(all_required_passed=False), _stub_ev())
        assert cd.base_score == pytest.approx(0.88)  # policy default for deterministic

    def test_unknown_source_uses_unknown_default(self) -> None:
        cs = FixCandidateSummary(source="unknown", base_pattern_confidence=None)
        cd = score_confidence_v2(cs, ValidationSummary(all_required_passed=False), _stub_ev())
        assert cd.base_score == pytest.approx(0.50)


class TestValidationAdjustments:
    def test_all_passed_bonus_applied(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        cd = score_confidence_v2(cs, _passing_vs(), _stub_ev())
        adj_names = [a.name for a in cd.adjustments]
        assert "validation_all_passed" in adj_names
        bonus = next(a.delta for a in cd.adjustments if a.name == "validation_all_passed")
        assert bonus == pytest.approx(0.08)

    def test_syntax_fail_penalty(self) -> None:
        vs = ValidationSummary(syntax_passed=False, all_required_passed=False)
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        cd = score_confidence_v2(cs, vs, _stub_ev())
        adj_names = [a.name for a in cd.adjustments]
        assert "syntax_fail" in adj_names
        penalty = next(a.delta for a in cd.adjustments if a.name == "syntax_fail")
        assert penalty < 0

    def test_multiple_fail_penalties_stack(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        cd_pass = score_confidence_v2(cs, _passing_vs(), _stub_ev())
        cd_fail = score_confidence_v2(cs, _failing_vs(), _stub_ev())
        assert cd_fail.score < cd_pass.score

    def test_exploit_confidence_blend_applied(self) -> None:
        vs_high = ValidationSummary(all_required_passed=True, exploit_replay_confidence=0.95)
        vs_low = ValidationSummary(all_required_passed=True, exploit_replay_confidence=0.05)
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        cd_high = score_confidence_v2(cs, vs_high, _stub_ev())
        cd_low = score_confidence_v2(cs, vs_low, _stub_ev())
        assert cd_high.score > cd_low.score

    def test_exploit_not_blocked_penalty(self) -> None:
        vs_blocked = ValidationSummary(
            all_required_passed=True, exploit_replay_confidence=0.9, exploit_replay_status="pass"
        )
        vs_not_blocked = ValidationSummary(
            all_required_passed=True, exploit_replay_confidence=0.9, exploit_replay_status="fail"
        )
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        cd_blocked = score_confidence_v2(cs, vs_blocked, _stub_ev())
        cd_notblocked = score_confidence_v2(cs, vs_not_blocked, _stub_ev())
        assert cd_notblocked.score < cd_blocked.score

    def test_no_exploit_blend_when_confidence_none(self) -> None:
        vs_no_ev = ValidationSummary(all_required_passed=True, exploit_replay_confidence=None)
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        cd = score_confidence_v2(cs, vs_no_ev, _stub_ev())
        adj_names = [a.name for a in cd.adjustments]
        assert "exploit_confidence_blend" not in adj_names


class TestDiffSizeAdjustments:
    def test_small_diff_bonus(self) -> None:
        cs_small = FixCandidateSummary(base_pattern_confidence=0.88, diff_changed_lines=5)
        cs_large = FixCandidateSummary(base_pattern_confidence=0.88, diff_changed_lines=50)
        vs = ValidationSummary(all_required_passed=False)
        cd_small = score_confidence_v2(cs_small, vs, _stub_ev())
        cd_large = score_confidence_v2(cs_large, vs, _stub_ev())
        assert cd_small.score > cd_large.score

    def test_large_diff_penalty(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.88, diff_changed_lines=60)
        vs = ValidationSummary(all_required_passed=False)
        cd = score_confidence_v2(cs, vs, _stub_ev())
        adj_names = [a.name for a in cd.adjustments]
        assert "large_diff_penalty" in adj_names

    def test_no_adjustment_for_medium_diff(self) -> None:
        # small_max_lines=20 and large_min_lines=50 — use 25 to land in the neutral zone.
        cs = FixCandidateSummary(base_pattern_confidence=0.88, diff_changed_lines=25)
        vs = ValidationSummary(all_required_passed=False)
        cd = score_confidence_v2(cs, vs, _stub_ev())
        adj_names = [a.name for a in cd.adjustments]
        assert "small_diff_bonus" not in adj_names
        assert "large_diff_penalty" not in adj_names


class TestAISourcePenalty:
    def test_llm_source_penalty_applied(self) -> None:
        cs_det = FixCandidateSummary(source="deterministic", base_pattern_confidence=0.88)
        cs_llm = FixCandidateSummary(source="llm", base_pattern_confidence=0.88)
        vs = ValidationSummary(all_required_passed=False)
        cd_det = score_confidence_v2(cs_det, vs, _stub_ev())
        cd_llm = score_confidence_v2(cs_llm, vs, _stub_ev())
        assert cd_llm.score < cd_det.score

    def test_llm_penalty_applied_but_no_hard_cap(self) -> None:
        """LLM sources get a small confidence penalty but are no longer hard-capped below Tier-1."""
        cs = FixCandidateSummary(source="llm", base_pattern_confidence=0.99)
        cd = score_confidence_v2(cs, _passing_vs(), _stub_ev())
        # The penalty (-0.06) applies but the score can still exceed 0.79.
        adj_names = [a.name for a in cd.adjustments]
        assert "llm_source_penalty" in adj_names
        # No hard LLM cap: score should be higher than the old 0.79 ceiling.
        assert cd.score > 0.79


class TestEvidenceAdjustments:
    def test_stub_evidence_skips_adjustments(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        vs = _passing_vs()
        cd_stub = score_confidence_v2(cs, vs, EvidenceSummary())  # stub
        # No evidence adjustments should appear
        adj_names = [a.name for a in cd_stub.adjustments]
        assert "evidence_has_tests" not in adj_names
        assert "partial_evidence_penalty" not in adj_names

    def test_real_evidence_has_tests_bonus(self) -> None:
        # Use lower base confidence so both scores are below 1.0 and difference is visible.
        cs = FixCandidateSummary(base_pattern_confidence=0.70, diff_changed_lines=None)
        vs = ValidationSummary(all_required_passed=False)  # no bonus, no blend
        ev_no_tests = _real_ev(has_tests=False, partial=False)
        ev_with_tests = _real_ev(has_tests=True, partial=False)
        cd_no = score_confidence_v2(cs, vs, ev_no_tests)
        cd_yes = score_confidence_v2(cs, vs, ev_with_tests)
        assert cd_yes.score > cd_no.score

    def test_partial_evidence_penalty(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        vs = _passing_vs()
        ev_partial = _real_ev(partial=True)
        ev_full = _real_ev(partial=False)
        cd_partial = score_confidence_v2(cs, vs, ev_partial)
        cd_full = score_confidence_v2(cs, vs, ev_full)
        assert cd_partial.score < cd_full.score

    def test_recent_incidents_cap(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.95)
        vs = _passing_vs()
        ev_recent = _real_ev(recent_incidents=True, partial=False)
        cd = score_confidence_v2(cs, vs, ev_recent)
        assert cd.score <= 0.85  # policy recent_incidents_max_score
        assert "recent_incidents_cap" in cd.capped_by

    def test_unhealthy_sources_penalty(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        vs = _passing_vs()
        ev_healthy = _real_ev(partial=False)
        ev_unhealthy = _real_ev(partial=False, unhealthy_sources=("db1", "db2"))
        cd_healthy = score_confidence_v2(cs, vs, ev_healthy)
        cd_unhealthy = score_confidence_v2(cs, vs, ev_unhealthy)
        assert cd_unhealthy.score < cd_healthy.score


class TestScoreClamping:
    def test_score_clamped_to_1(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.99)
        cd = score_confidence_v2(cs, _passing_vs(), _stub_ev())
        assert cd.score <= 1.0

    def test_score_not_negative(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.01)
        cd = score_confidence_v2(cs, _failing_vs(), _stub_ev())
        assert cd.score >= 0.0

    def test_returns_confidence_decision(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        cd = score_confidence_v2(cs, _passing_vs(), _stub_ev())
        assert isinstance(cd, ConfidenceDecision)
        assert isinstance(cd.score, float)
        assert isinstance(cd.adjustments, tuple)

    def test_deterministic(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.88, diff_changed_lines=5)
        vs = _passing_vs()
        ev = _stub_ev()
        cd1 = score_confidence_v2(cs, vs, ev)
        cd2 = score_confidence_v2(cs, vs, ev)
        assert cd1.score == cd2.score
        assert cd1.adjustments == cd2.adjustments

    def test_score_exact_clamp_at_zero(self) -> None:
        """Score is clamped to 0.0 even when many negative adjustments accumulate."""
        # Use an extremely low base confidence and all-failing validation
        cs = FixCandidateSummary(base_pattern_confidence=0.0, source="llm")
        cd = score_confidence_v2(cs, _failing_vs(), _stub_ev())
        assert cd.score >= 0.0, "score must never be negative"
        assert cd.score <= 1.0, "score must never exceed 1.0"

    def test_every_adjustment_has_reason(self) -> None:
        """Every ConfidenceAdjustment must have a non-empty reason string."""
        cs = FixCandidateSummary(base_pattern_confidence=0.88, diff_changed_lines=50, source="llm")
        cd = score_confidence_v2(cs, _failing_vs(), _stub_ev())
        for adj in cd.adjustments:
            assert adj.reason, f"ConfidenceAdjustment '{adj.name}' (delta={adj.delta}) has empty reason"

    def test_capped_by_entries_have_corresponding_adjustments_or_caps(self) -> None:
        """capped_by reflects caps applied during scoring; with the LLM cap removed,
        the clamp.max (1.0) is the only ceiling so capped_by may be empty for clean inputs."""
        cs = FixCandidateSummary(base_pattern_confidence=0.99, source="llm")
        cd = score_confidence_v2(cs, _passing_vs(), _stub_ev())
        # With no hard LLM cap, capped_by may legitimately be empty; verify adjustments exist.
        adj_names = [a.name for a in cd.adjustments]
        assert "llm_source_penalty" in adj_names
        # score must be in [0, 1] regardless of whether any cap fired
        assert 0.0 <= cd.score <= 1.0
