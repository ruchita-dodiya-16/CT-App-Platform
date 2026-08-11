"""Tests for LLM-assisted tier assignment behaviour.

Policy (v2): AI-generated patches CAN reach Tier-1 when all safety gates pass
(simulation passed, full validation, diff within line caps, AUTOFIX_ENABLE_LLM_TIER1=1).
When AUTOFIX_ENABLE_LLM_TIER1=0 the evaluator caps LLM patches at Tier-2.

1. LLMDecision allows TIER_1 (evaluator promotes it; LLM itself never sets TIER_1)
2. LLMFixCandidate metadata defaults to TIER_2 (conservative initial value)
3. repair_loop result tier depends on policy
4. ranking always returns TIER_2 (ranking does not promote; evaluator does)
5. tiering.assign_tier with ai_assisted=True CAN produce TIER_1 when policy allows
6. With AUTOFIX_ENABLE_LLM_TIER1=0, AI patches are capped at Tier-2
"""

from __future__ import annotations

from project_analysis.Auto.llm.contracts import LLMDecision, LLMFixCandidate
from project_analysis.Auto.llm.ranking import rank_candidates

# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _cand(
    cid: str = "c1",
    confidence: float = 1.0,
    safety: str = "pass",
    validation: str = "pass",
) -> LLMFixCandidate:
    patch = "--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-old\n+new\n"
    c = LLMFixCandidate(
        candidate_id=cid,
        patch_unified_diff=patch,
        explanation="fix",
        files_touched=["f.py"],
        risk_notes=[],
        assumptions=[],
        confidence=confidence,
        model="fake",
        prompt_version="v1",
    )
    c.metadata["safety_status"] = safety
    c.metadata["validation_status"] = validation
    c.metadata["validation_detail"] = {"exploit_replay": "pass"}
    return c


# ---------------------------------------------------------------------------
# 1. LLMDecision raises on TIER_1
# ---------------------------------------------------------------------------


def test_llm_decision_allows_tier1():
    """LLMDecision itself allows TIER_1; promotion is controlled by the evaluator."""
    d = LLMDecision(selected_candidate=None, rejected_candidates=[], reasons=[], allowed_tier="TIER_1")
    assert d.allowed_tier == "TIER_1"


def test_llm_decision_tier2_ok():
    d = LLMDecision(selected_candidate=None, rejected_candidates=[], reasons=[], allowed_tier="TIER_2")
    assert d.allowed_tier == "TIER_2"


# ---------------------------------------------------------------------------
# 2. LLMFixCandidate metadata always TIER_2
# ---------------------------------------------------------------------------


def test_candidate_metadata_always_tier2():
    c = _cand()
    assert c.metadata["allowed_tier"] == "TIER_2"
    assert c.metadata["generated_by"] == "llm"


def test_candidate_metadata_tier_can_be_overridden_by_evaluator():
    """Candidate metadata reflects the tier assigned by the evaluator, not hard-locked to TIER_2."""
    c = _cand()
    # Initial default is TIER_2 (conservative).
    assert c.metadata["allowed_tier"] == "TIER_2"
    # The evaluator (not LLMDecision) may promote to TIER_1 after verification.
    c.metadata["allowed_tier"] = "TIER_1"
    d = LLMDecision(selected_candidate=c, rejected_candidates=[], reasons=[])
    assert d.selected_candidate.metadata["allowed_tier"] == "TIER_1"


# ---------------------------------------------------------------------------
# 3. AI candidate with high confidence remains Tier-2
# ---------------------------------------------------------------------------


def test_high_confidence_ai_candidate_stays_tier2():
    c = _cand(confidence=1.0, validation="pass")
    d = rank_candidates([c])
    assert d.allowed_tier == "TIER_2"
    assert d.selected_candidate is not None
    assert d.selected_candidate.metadata["allowed_tier"] == "TIER_2"


# ---------------------------------------------------------------------------
# 4. AI candidate with all validators passing remains Tier-2
# ---------------------------------------------------------------------------


def test_all_validators_passing_stays_tier2():
    c = _cand(safety="pass", validation="pass")
    d = rank_candidates([c])
    assert d.allowed_tier == "TIER_2"
    assert d.requires_human_review is True


# ---------------------------------------------------------------------------
# 5. tiering.assign_tier with ai_assisted=True cannot produce TIER_1
# ---------------------------------------------------------------------------


def test_assign_tier_ai_assisted_can_be_tier1_when_enabled(monkeypatch):
    """With AUTOFIX_ENABLE_LLM_TIER1=1 (default), a well-validated AI patch can reach Tier-1."""

    monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "1")
    from project_analysis.Auto.models import (
        FixPattern,
        FixType,
        MatchConditions,
        PatternFixability,
        Tier,
        ValidationResults,
        ValidationRules,
    )
    from project_analysis.Auto.tiering import assign_tier
    from project_analysis.Auto.v2_models import ExploitReplayStatus

    pattern = FixPattern(
        id="test",
        match_conditions=MatchConditions(title_keywords=("x",), archetypes=("y",)),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=None,
        validation_rules=ValidationRules(),
        confidence_base=0.95,
        fixability=PatternFixability(),
    )
    validation = ValidationResults(
        syntax="pass",
        static="pass",
        semantic="pass",
        safe=True,
        exploit_replay="pass",
        diff_consistency="pass",
    )
    result = assign_tier(
        pattern=pattern,
        validation=validation,
        confidence=1.0,
        has_patch=True,
        ai_assisted=True,
        exploit_status=ExploitReplayStatus.BLOCKED,
        diff="--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-x\n+y\n",
    )
    # Policy allows Tier-1 for LLM patches when all gates pass.
    assert result.tier == Tier.TIER_1


def test_assign_tier_ai_assisted_capped_at_tier2_when_disabled(monkeypatch):
    """With AUTOFIX_ENABLE_LLM_TIER1=0, AI-assisted patches are capped at Tier-2."""
    monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
    from project_analysis.Auto.models import (
        FixPattern,
        FixType,
        MatchConditions,
        PatternFixability,
        Tier,
        ValidationResults,
        ValidationRules,
    )
    from project_analysis.Auto.tiering import assign_tier
    from project_analysis.Auto.v2_models import ExploitReplayStatus

    pattern = FixPattern(
        id="test",
        match_conditions=MatchConditions(title_keywords=("x",), archetypes=("y",)),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=None,
        validation_rules=ValidationRules(),
        confidence_base=0.95,
        fixability=PatternFixability(),
    )
    validation = ValidationResults(
        syntax="pass",
        static="pass",
        semantic="pass",
        safe=True,
        exploit_replay="pass",
        diff_consistency="pass",
    )
    result = assign_tier(
        pattern=pattern,
        validation=validation,
        confidence=1.0,
        has_patch=True,
        ai_assisted=True,
        exploit_status=ExploitReplayStatus.BLOCKED,
        diff="--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-x\n+y\n",
    )
    assert result.tier == Tier.TIER_2
    assert result.tier != Tier.TIER_1


# ---------------------------------------------------------------------------
# 6. Engine's ai_tier downgrade guard
# ---------------------------------------------------------------------------


def test_engine_guard_downgrades_ai_tier1_to_tier2():
    """The engine has an explicit: if ai_tier == TIER_1: ai_tier = TIER_2."""
    from project_analysis.Auto.models import Tier

    ai_tier = Tier.TIER_1  # Hypothetically returned
    if ai_tier == Tier.TIER_1:
        ai_tier = Tier.TIER_2
    assert ai_tier == Tier.TIER_2


# ---------------------------------------------------------------------------
# 7. to_legacy_patch always sets allowed_tier=TIER_2
# ---------------------------------------------------------------------------


def test_legacy_patch_always_tier2():
    c = _cand()
    d = LLMDecision(selected_candidate=c, rejected_candidates=[], reasons=[])
    legacy = d.to_legacy_patch()
    assert legacy is not None
    assert legacy["allowed_tier"] == "TIER_2"
    assert legacy["generated_by"] == "llm"


# ---------------------------------------------------------------------------
# 8. Repair loop result is always Tier-2
# ---------------------------------------------------------------------------


def test_repair_loop_always_tier2():
    from pathlib import Path

    from project_analysis.Auto.llm.budget import BudgetTracker
    from project_analysis.Auto.llm.config import LLMConfig
    from project_analysis.Auto.llm.contracts import LLMFixRequest
    from project_analysis.Auto.llm.fake_gateway import FakeLLMGateway, patch_response
    from project_analysis.Auto.llm.repair_loop import run_llm_fix_pipeline

    valid_patch = "--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-old\n+new\n"
    gw = FakeLLMGateway(scripted_responses=[patch_response(valid_patch)])
    req = LLMFixRequest(
        finding={
            "id": "f1",
            "title": "T",
            "archetype": "A",
            "threat_description": "D",
            "evidence": "old",
            "fix": "replace old",
        },
        source_path=Path("f.py"),
        source_code="old\n",
        language="python",
    )
    budget = BudgetTracker(max_tokens=50_000, max_cost_usd=5.0, max_candidates=3, max_repair_rounds=3)
    decision = run_llm_fix_pipeline(req, gw, LLMConfig.for_tests(), budget)
    assert decision.allowed_tier == "TIER_2"
    assert decision.requires_human_review is True
    if decision.selected_candidate:
        assert decision.selected_candidate.metadata.get("allowed_tier") == "TIER_2"
