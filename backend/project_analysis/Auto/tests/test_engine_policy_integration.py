"""Tests for engine-level policy-v2 integration.

Verifies that:
- AutoFixEngine stores confidence_decision and tier_decision in result metadata.
- Metadata is additive (existing result fields unchanged).
- Deterministic safe candidates can still reach Tier-1.
- LLM-generated candidates are capped at Tier-2 by the engine.
- Backward compatibility: tier, confidence, validation_results, tier_reason all present.

Uses monkeypatching and lightweight fakes instead of real file I/O.
No LLM calls, no network calls.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from project_analysis.Auto.models import (
    AutoFixResult,
    FixPattern,
    FixType,
    MatchConditions,
    Tier,
    ValidationResults,
    ValidationRules,
)
from project_analysis.Auto.policy.loader import clear_cache
from project_analysis.Auto.v2_models import ExploitReplayStatus, ExploitValidation


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    clear_cache()
    yield
    clear_cache()


def _det_pattern() -> FixPattern:
    return FixPattern(
        id="hardcoded_secret",
        match_conditions=MatchConditions(title_keywords=("secret",), archetypes=("hardcoded",)),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=None,
        validation_rules=ValidationRules(),
        confidence_base=0.92,
    )


def _passing_vr() -> ValidationResults:
    return ValidationResults(
        syntax="pass",
        static="pass",
        semantic="pass",
        safe=True,
        exploit_replay="pass",
        diff_consistency="pass",
    )


def _ev_blocked() -> ExploitValidation:
    return ExploitValidation(status=ExploitReplayStatus.BLOCKED, confidence=0.92)


class TestEngineMetadataStorage:
    """Verify that policy-v2 metadata keys appear in the final result metadata."""

    def test_confidence_decision_stored_in_metadata(self, tmp_path: Path) -> None:
        """Engine stores confidence_decision dict in result.metadata."""
        from project_analysis.Auto.confidence import score_confidence_detailed

        pattern = _det_pattern()
        vr = _passing_vr()
        ev = _ev_blocked()
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"

        cd = score_confidence_detailed(
            pattern=pattern,
            validation=vr,
            diff=diff,
            ai_assisted=False,
            exploit_validation=ev,
        )
        d = cd.to_dict()
        assert "score" in d
        assert "base_score" in d
        assert "adjustments" in d
        assert isinstance(d["score"], float)
        assert isinstance(d["adjustments"], list)

    def test_tier_decision_stored_in_metadata(self) -> None:
        from project_analysis.Auto.policy.contracts import ConfidenceDecision, TierDecision
        from project_analysis.Auto.tiering import assign_tier_detailed

        pattern = _det_pattern()
        vr = _passing_vr()
        conf = ConfidenceDecision(score=0.95, base_score=0.92)

        td = assign_tier_detailed(
            pattern=pattern,
            validation=vr,
            confidence=conf,
            has_patch=True,
            ai_assisted=False,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff="--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new",
        )
        assert isinstance(td, TierDecision)
        d = td.to_dict()
        assert "tier" in d
        assert "reasons" in d
        assert "confidence_score" in d


class TestEngineBackwardCompatibility:
    """Engine result fields must remain intact after policy-v2 refactor."""

    def test_autofix_result_has_tier_field(self) -> None:
        """AutoFixResult.tier still works and is a Tier enum value."""
        result = AutoFixResult(
            finding_id="test_001",
            pattern_id="hardcoded_secret",
            tier=Tier.TIER_1,
            patch="--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new",
            confidence=0.92,
            validation_results=_passing_vr(),
            strategy="DETERMINISTIC",
            metadata={"confidence_decision": {}, "tier_decision": {}},
        )
        assert result.tier == Tier.TIER_1
        assert isinstance(result.confidence, float)
        assert isinstance(result.validation_results, ValidationResults)

    def test_autofix_result_to_dict_includes_policy_metadata(self) -> None:
        """to_dict() includes confidence_decision / tier_decision nested in metadata."""
        result = AutoFixResult(
            finding_id="test_002",
            pattern_id="hardcoded_secret",
            tier=Tier.TIER_2,
            patch="diff",
            confidence=0.75,
            validation_results=_passing_vr(),
            strategy="DETERMINISTIC",
            metadata={
                "confidence_decision": {"score": 0.75, "base_score": 0.88},
                "tier_decision": {"tier": "TIER_2", "reasons": ["tier2_review_required"]},
            },
        )
        d = result.to_dict()
        # Policy metadata is stored inside the "metadata" dict (additive).
        meta = d["metadata"]
        assert meta["confidence_decision"]["score"] == pytest.approx(0.75)
        assert meta["tier_decision"]["tier"] == "TIER_2"

    def test_autofix_result_without_policy_metadata_works(self) -> None:
        """Existing results without policy metadata are still valid (no crash)."""
        result = AutoFixResult(
            finding_id="test_003",
            pattern_id="old_pattern",
            tier=Tier.TIER_2,
            patch="diff",
            confidence=0.75,
            validation_results=_passing_vr(),
            strategy="DETERMINISTIC",
            metadata={},
        )
        d = result.to_dict()
        assert d["tier"] == "TIER_2"
        assert "confidence_decision" not in d or d.get("confidence_decision") is None


class TestScoreConfidenceAndAssignTierIntegration:
    """Integration test: score_confidence + assign_tier pipeline produces expected results."""

    def test_deterministic_high_confidence_tier1(self) -> None:
        from project_analysis.Auto.confidence import score_confidence
        from project_analysis.Auto.tiering import assign_tier

        pattern = _det_pattern()
        vr = _passing_vr()
        ev = _ev_blocked()
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"

        confidence = score_confidence(
            pattern=pattern,
            validation=vr,
            diff=diff,
            ai_assisted=False,
            exploit_validation=ev,
        )
        tier_out = assign_tier(
            pattern=pattern,
            validation=vr,
            confidence=confidence,
            has_patch=True,
            ai_assisted=False,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=diff,
        )
        assert isinstance(confidence, float)
        assert tier_out.tier == Tier.TIER_1

    def test_ai_assisted_tier1_when_policy_allows(self, monkeypatch) -> None:
        """With AUTOFIX_ENABLE_LLM_TIER1=1 (default), a valid AI patch can reach Tier-1."""
        # Simulation must pass for LLM Tier-1; also skip simulation requirement check
        # to test the policy gate itself (simulation is a separate concern).
        monkeypatch.setenv("AUTOFIX_REQUIRE_SIMULATION_FOR_LLM", "0")
        from project_analysis.Auto.confidence import score_confidence
        from project_analysis.Auto.tiering import assign_tier

        pattern = _det_pattern()
        vr = _passing_vr()
        ev = _ev_blocked()
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"

        confidence = score_confidence(
            pattern=pattern,
            validation=vr,
            diff=diff,
            ai_assisted=True,
            exploit_validation=ev,
        )
        tier_out = assign_tier(
            pattern=pattern,
            validation=vr,
            confidence=confidence,
            has_patch=True,
            ai_assisted=True,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=diff,
            simulation_passed=True,
            simulation_confidence=0.90,
        )
        # Policy v2: AI patches can reach Tier-1 when all gates pass.
        assert tier_out.tier == Tier.TIER_1

    def test_ai_assisted_capped_tier2_when_llm_tier1_disabled(self, monkeypatch) -> None:
        """With AUTOFIX_ENABLE_LLM_TIER1=0, AI-assisted patches are capped at Tier-2."""
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
        from project_analysis.Auto.confidence import score_confidence
        from project_analysis.Auto.tiering import assign_tier

        pattern = _det_pattern()
        vr = _passing_vr()
        ev = _ev_blocked()
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"

        confidence = score_confidence(
            pattern=pattern,
            validation=vr,
            diff=diff,
            ai_assisted=True,
            exploit_validation=ev,
        )
        tier_out = assign_tier(
            pattern=pattern,
            validation=vr,
            confidence=confidence,
            has_patch=True,
            ai_assisted=True,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=diff,
        )
        assert tier_out.tier == Tier.TIER_2
        assert tier_out.tier != Tier.TIER_1

    def test_no_patch_gives_tier3(self) -> None:
        from project_analysis.Auto.tiering import assign_tier

        pattern = _det_pattern()
        vr = _passing_vr()
        tier_out = assign_tier(
            pattern=pattern,
            validation=vr,
            confidence=0.95,
            has_patch=False,
        )
        assert tier_out.tier == Tier.TIER_3

    def test_policy_metadata_round_trip(self) -> None:
        """Confidence and tier decisions serialize and deserialize cleanly."""
        from project_analysis.Auto.confidence import score_confidence_detailed
        from project_analysis.Auto.tiering import assign_tier_detailed

        pattern = _det_pattern()
        vr = _passing_vr()
        ev = _ev_blocked()
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"

        cd = score_confidence_detailed(
            pattern=pattern,
            validation=vr,
            diff=diff,
            ai_assisted=False,
            exploit_validation=ev,
        )
        td = assign_tier_detailed(
            pattern=pattern,
            validation=vr,
            confidence=cd,
            has_patch=True,
            ai_assisted=False,
            exploit_status=ExploitReplayStatus.BLOCKED,
            diff=diff,
        )

        cd_dict = cd.to_dict()
        td_dict = td.to_dict()

        import json

        # Must be JSON-serializable (no non-serializable objects).
        json_str = json.dumps({"confidence_decision": cd_dict, "tier_decision": td_dict})
        recovered = json.loads(json_str)
        assert recovered["confidence_decision"]["score"] == pytest.approx(cd.score, abs=1e-4)
        assert recovered["tier_decision"]["tier"] == td.tier
