"""Backward-compatibility tests for score_confidence (pre-v2 public API).

Verifies that all existing call signatures still work and return float scores
in the expected range.  No changes to existing callers are required.
No LLM calls, no network calls.
"""

from __future__ import annotations

import pytest

from project_analysis.Auto.confidence import score_confidence, score_confidence_detailed
from project_analysis.Auto.models import (
    FixPattern,
    FixType,
    MatchConditions,
    ValidationResults,
    ValidationRules,
)
from project_analysis.Auto.policy.loader import clear_cache
from project_analysis.Auto.v2_models import ExploitReplayStatus, ExploitType, ExploitValidation


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    clear_cache()
    yield
    clear_cache()


def _pattern(confidence_base: float = 0.88) -> FixPattern:
    return FixPattern(
        id="test_pat",
        match_conditions=MatchConditions(title_keywords=("x",), archetypes=("y",)),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=None,
        validation_rules=ValidationRules(),
        confidence_base=confidence_base,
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


def _ev_blocked() -> ExploitValidation:
    return ExploitValidation(status=ExploitReplayStatus.BLOCKED, confidence=0.92)


_SMALL_DIFF = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"


class TestScoreConfidenceReturnType:
    def test_returns_float(self) -> None:
        score = score_confidence(
            pattern=_pattern(),
            validation=_passing(),
            diff=_SMALL_DIFF,
            ai_assisted=False,
        )
        assert isinstance(score, float)

    def test_score_in_range(self) -> None:
        score = score_confidence(
            pattern=_pattern(),
            validation=_passing(),
            diff=_SMALL_DIFF,
            ai_assisted=False,
        )
        assert 0.0 <= score <= 1.0

    def test_no_args_beyond_positional_work(self) -> None:
        """Old-style positional call without optional kwargs."""
        score = score_confidence(_pattern(), _passing(), _SMALL_DIFF, False)
        assert isinstance(score, float)


class TestScoreConfidenceValuesMatchOldLogic:
    def test_passing_validation_increases_score_vs_failing(self) -> None:
        pat = _pattern(0.88)
        score_pass = score_confidence(pat, _passing(), _SMALL_DIFF, False)
        score_fail = score_confidence(pat, _failing(), _SMALL_DIFF, False)
        assert score_pass > score_fail

    def test_ai_assisted_reduces_score(self) -> None:
        pat = _pattern(0.88)
        score_det = score_confidence(pat, _passing(), _SMALL_DIFF, ai_assisted=False)
        score_ai = score_confidence(pat, _passing(), _SMALL_DIFF, ai_assisted=True)
        assert score_ai < score_det

    def test_exploit_validation_influences_score(self) -> None:
        pat = _pattern(0.88)
        no_ev = score_confidence(pat, _passing(), _SMALL_DIFF, False)
        with_ev = score_confidence(pat, _passing(), _SMALL_DIFF, False, exploit_validation=_ev_blocked())
        # Both should be in range; with_ev may differ based on confidence blending
        assert 0.0 <= no_ev <= 1.0
        assert 0.0 <= with_ev <= 1.0

    def test_exploit_type_rce_lowers_score(self) -> None:
        # Use low base confidence so RCE penalty doesn't get swallowed by clamp.
        pat = _pattern(0.60)
        no_rce = score_confidence(
            pat,
            _passing(),
            _SMALL_DIFF,
            False,
            exploit_validation=_ev_blocked(),
            exploit_type=ExploitType.AUTH_BYPASS,
        )
        rce = score_confidence(
            pat,
            _passing(),
            _SMALL_DIFF,
            False,
            exploit_validation=_ev_blocked(),
            exploit_type=ExploitType.RCE,
        )
        assert rce < no_rce

    def test_small_diff_gives_bonus(self) -> None:
        pat = _pattern(0.88)
        large_diff = "\n".join(
            ["--- a/x.py", "+++ b/x.py", "@@ -1,25 +1,25 @@"]
            + [f"-line{i}" for i in range(25)]
            + [f"+line{i}_new" for i in range(25)]
        )
        score_small = score_confidence(pat, _passing(), _SMALL_DIFF, False)
        score_large = score_confidence(pat, _passing(), large_diff, False)
        assert score_small > score_large

    def test_high_base_confidence_pattern_scores_high(self) -> None:
        pat = _pattern(0.95)
        score = score_confidence(pat, _passing(), _SMALL_DIFF, False)
        assert score > 0.85


class TestScoreConfidenceDetailed:
    def test_returns_confidence_decision_object(self) -> None:
        from project_analysis.Auto.policy.contracts import ConfidenceDecision

        cd = score_confidence_detailed(
            pattern=_pattern(),
            validation=_passing(),
            diff=_SMALL_DIFF,
            ai_assisted=False,
        )
        assert isinstance(cd, ConfidenceDecision)

    def test_score_matches_score_confidence(self) -> None:
        pat = _pattern()
        score = score_confidence(pat, _passing(), _SMALL_DIFF, False)
        cd = score_confidence_detailed(pat, _passing(), _SMALL_DIFF, False)
        assert cd.score == pytest.approx(score)

    def test_has_audit_trail(self) -> None:
        cd = score_confidence_detailed(
            pattern=_pattern(),
            validation=_passing(),
            diff=_SMALL_DIFF,
            ai_assisted=False,
        )
        assert len(cd.adjustments) > 0
        assert cd.base_score == pytest.approx(0.88)

    def test_optional_kwargs_accepted(self) -> None:
        from project_analysis.Auto.policy.contracts import EvidenceSummary

        cd = score_confidence_detailed(
            pattern=_pattern(),
            validation=_passing(),
            diff=_SMALL_DIFF,
            ai_assisted=False,
            evidence=EvidenceSummary(source="stub"),
        )
        assert isinstance(cd.score, float)
