"""Tests for evidence-based policy gates.

Covers: stub vs real evidence, test coverage gate (env var), partial evidence
cap (env var), recent incidents cap, hot path gate, unhealthy sources.
Evidence gates are skipped for stub evidence to preserve backward compat.
No LLM calls, no network calls.
"""

from __future__ import annotations

import pytest

from project_analysis.Auto.policy import reasons as R
from project_analysis.Auto.policy.contracts import (
    ConfidenceDecision,
    EvidenceSummary,
    FixCandidateSummary,
    ValidationSummary,
)
from project_analysis.Auto.policy.evaluator import assign_tier_v2, score_confidence_v2
from project_analysis.Auto.policy.loader import clear_cache


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    clear_cache()
    yield
    clear_cache()


def _tier1_cs() -> FixCandidateSummary:
    return FixCandidateSummary(
        source="deterministic",
        base_pattern_confidence=0.92,
        diff_changed_lines=3,
        files_touched=1,
        metadata={"has_patch": True, "exploit_type": "", "exploit_status": "BLOCKED"},
    )


def _tier1_vs() -> ValidationSummary:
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


def _high_conf() -> ConfidenceDecision:
    return ConfidenceDecision(score=0.95, base_score=0.92)


# ---------------------------------------------------------------------------
# Stub evidence skips gates (backward compat)
# ---------------------------------------------------------------------------


class TestStubEvidenceSkipsGates:
    def test_stub_evidence_does_not_block_tier1(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1", "1")
        ev_stub = EvidenceSummary()  # source="stub", has_tests=False
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), ev_stub, _high_conf())
        # With stub evidence, test coverage gate should NOT apply → Tier-1 still possible
        assert td.tier == "TIER_1", "Stub evidence must not block Tier-1 even when test coverage gate is enabled"

    def test_stub_evidence_no_confidence_adjustments(self) -> None:
        cs = _tier1_cs()
        ev_stub = EvidenceSummary()  # stub, has_tests=False, partial=True
        cd = score_confidence_v2(cs, _tier1_vs(), ev_stub)
        adj_names = [a.name for a in cd.adjustments]
        # No evidence-based adjustments should be present for stub
        evidence_adj_names = {
            "evidence_has_tests",
            "evidence_has_owner",
            "partial_evidence_penalty",
            "unhealthy_sources_penalty",
            "recent_incidents_penalty",
            "hot_path_no_tests_penalty",
        }
        assert not (evidence_adj_names & set(adj_names)), (
            f"Stub evidence produced evidence adjustments: {set(adj_names) & evidence_adj_names}"
        )


# ---------------------------------------------------------------------------
# Test coverage gate
# ---------------------------------------------------------------------------


class TestTestCoverageGate:
    def test_no_tests_blocks_tier1_when_gate_enabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1", "1")
        ev = EvidenceSummary(source="context_graph", has_tests=False, partial=False)
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), ev, _high_conf())
        assert td.tier == "TIER_2"
        assert R.NO_TEST_COVERAGE_EVIDENCE in td.reasons

    def test_with_tests_allows_tier1_when_gate_enabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1", "1")
        ev = EvidenceSummary(source="context_graph", has_tests=True, partial=False)
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), ev, _high_conf())
        assert td.tier == "TIER_1"
        assert R.NO_TEST_COVERAGE_EVIDENCE not in td.reasons

    def test_gate_disabled_no_tests_still_allows_tier1(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1", "0")
        ev = EvidenceSummary(source="context_graph", has_tests=False, partial=False)
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), ev, _high_conf())
        assert td.tier == "TIER_1"

    def test_gate_unset_defaults_to_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1", raising=False)
        ev = EvidenceSummary(source="context_graph", has_tests=False, partial=False)
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), ev, _high_conf())
        assert td.tier == "TIER_1"


# ---------------------------------------------------------------------------
# Partial evidence cap
# ---------------------------------------------------------------------------


class TestPartialEvidenceCap:
    def test_partial_evidence_blocks_tier1_when_gate_enabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AUTOFIX_POLICY_FAIL_ON_PARTIAL_EVIDENCE", "1")
        ev = EvidenceSummary(source="context_graph", partial=True, has_tests=True)
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), ev, _high_conf())
        assert td.tier == "TIER_2"
        assert R.PARTIAL_EVIDENCE_CAP in td.reasons

    def test_full_evidence_allows_tier1_when_gate_enabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AUTOFIX_POLICY_FAIL_ON_PARTIAL_EVIDENCE", "1")
        ev = EvidenceSummary(source="context_graph", partial=False, has_tests=True)
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), ev, _high_conf())
        assert td.tier == "TIER_1"

    def test_partial_confidence_cap_applied(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.99)
        ev = EvidenceSummary(source="context_graph", partial=True)
        cd = score_confidence_v2(cs, _tier1_vs(), ev)
        assert cd.score <= 0.90  # partial_evidence_max_score cap


# ---------------------------------------------------------------------------
# Recent incidents cap
# ---------------------------------------------------------------------------


class TestRecentIncidentsCap:
    def test_recent_incidents_blocks_tier1(self) -> None:
        ev = EvidenceSummary(source="context_graph", recent_incidents=True, partial=False)
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), ev, _high_conf())
        assert td.tier == "TIER_2"
        assert R.RECENT_INCIDENTS_CAP in td.reasons

    def test_recent_incidents_confidence_cap(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.99)
        ev = EvidenceSummary(source="context_graph", recent_incidents=True, partial=False)
        cd = score_confidence_v2(cs, _tier1_vs(), ev)
        assert cd.score <= 0.85  # recent_incidents_max_score cap
        assert R.RECENT_INCIDENTS_CAP in cd.capped_by


# ---------------------------------------------------------------------------
# Hot path gate
# ---------------------------------------------------------------------------


class TestHotPathGate:
    def test_hot_path_without_tests_blocks_tier1(self) -> None:
        ev = EvidenceSummary(source="context_graph", is_hot_path=True, has_tests=False, partial=False)
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), ev, _high_conf())
        assert td.tier == "TIER_2"
        assert R.HOT_PATH_WITHOUT_TESTS in td.reasons

    def test_hot_path_with_tests_allows_tier1(self) -> None:
        ev = EvidenceSummary(source="context_graph", is_hot_path=True, has_tests=True, partial=False)
        td = assign_tier_v2(_tier1_cs(), _tier1_vs(), ev, _high_conf())
        assert td.tier == "TIER_1"


# ---------------------------------------------------------------------------
# Unhealthy sources
# ---------------------------------------------------------------------------


class TestUnhealthySources:
    def test_unhealthy_sources_lower_confidence(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        ev_healthy = EvidenceSummary(source="context_graph", partial=False)
        ev_unhealthy = EvidenceSummary(source="context_graph", partial=False, unhealthy_sources=("db1", "db2"))
        cd_healthy = score_confidence_v2(cs, _tier1_vs(), ev_healthy)
        cd_unhealthy = score_confidence_v2(cs, _tier1_vs(), ev_unhealthy)
        assert cd_unhealthy.score < cd_healthy.score

    def test_multiple_unhealthy_sources_stack(self) -> None:
        cs = FixCandidateSummary(base_pattern_confidence=0.88)
        ev_one = EvidenceSummary(source="context_graph", partial=False, unhealthy_sources=("db1",))
        ev_two = EvidenceSummary(source="context_graph", partial=False, unhealthy_sources=("db1", "db2"))
        cd_one = score_confidence_v2(cs, _tier1_vs(), ev_one)
        cd_two = score_confidence_v2(cs, _tier1_vs(), ev_two)
        assert cd_two.score < cd_one.score
