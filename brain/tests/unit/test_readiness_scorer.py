"""Unit tests for readiness_scorer pure function."""

from __future__ import annotations

import pytest


def test_score_components_returns_band() -> None:
    pytest.importorskip("brain_linkers.readiness_scorer")
    from brain_linkers.readiness_scorer import score_components

    components = {
        "plan_check_pass_rate": 0.9,
        "risk_score": 0.2,
        "human_review_coverage": 0.7,
        "precedent_safety": 0.85,
    }
    out = score_components(components)
    assert "score" in out and "band" in out
    assert out["band"] in {"green", "amber", "red"}
    assert 0.0 <= out["score"] <= 1.0


def test_score_components_red_when_high_risk() -> None:
    pytest.importorskip("brain_linkers.readiness_scorer")
    from brain_linkers.readiness_scorer import score_components

    out = score_components(
        {
            "plan_check_pass_rate": 0.4,
            "risk_score": 0.95,
            "human_review_coverage": 0.0,
            "precedent_safety": 0.2,
        }
    )
    assert out["band"] == "red"
