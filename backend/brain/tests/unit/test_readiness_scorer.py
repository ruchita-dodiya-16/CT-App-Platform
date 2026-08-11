"""Unit tests for readiness_scorer pure function."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest


def test_score_components_returns_band() -> None:
    pytest.importorskip("brain_linkers.readiness_scorer")
    from brain_linkers.readiness_scorer import NeoRollup, score_components

    out = score_components(
        NeoRollup(
            change_id="chg_1",
            org_id=1,
            n_plan_total=10,
            n_plan_pass=9,
            n_ci_runs=2,
            sum_passed=19,
            sum_total=20,
            n_actions=2,
            n_reviewed=2,
            precedents=[{"change_id": "chg_prev", "outcome": "clean"}],
            criticality="tier_2",
            criticality_present=True,
            n_services_touched=1,
        ),
        weights_version="prs_v2",
        now=datetime.now(UTC),
    )
    assert "score" in out and "band" in out
    assert out["band"] in {"ready", "warn", "blocked"}
    assert 0 <= out["score"] <= 100


def test_score_components_red_when_high_risk() -> None:
    pytest.importorskip("brain_linkers.readiness_scorer")
    from brain_linkers.readiness_scorer import NeoRollup, score_components

    out = score_components(
        NeoRollup(
            change_id="chg_2",
            org_id=1,
            n_plan_total=5,
            n_plan_pass=2,
            n_ci_runs=1,
            sum_passed=1,
            sum_total=5,
            n_actions=2,
            n_reviewed=0,
            precedents=[{"change_id": "chg_bad", "outcome": "incident"}],
            risks=[{"severity": "critical"} for _ in range(4)],
            criticality="tier_0",
            criticality_present=True,
            n_services_touched=2,
        ),
        weights_version="prs_v2",
        now=datetime.now(UTC),
    )
    assert out["band"] == "blocked"
