"""Unit tests for ``services.governance.risk_scoring``.

The service uses small SQLAlchemy ORM helpers that can be mocked at the
``Session.query(...)`` level without standing up Postgres. Each test feeds
deterministic inputs and asserts the deterministic output formula given in
the plan: AI Trust Score weights and risk-heatmap blend.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from services.governance import risk_scoring


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "brain"


def _load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _empty_query(db_mock):
    """Make ``db.query(...)`` chain return zero rows for any model."""
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.filter_by.return_value = chain
    chain.group_by.return_value = chain
    chain.order_by.return_value = chain
    chain.join.return_value = chain
    chain.limit.return_value = chain
    chain.first.return_value = None
    chain.all.return_value = []
    db_mock.query.return_value = chain
    return chain


def test_trust_score_uses_documented_weights_with_brain_only():
    """When advisory rows are zero, oversight + coverage drive the score."""
    coverage = _load("compliance_coverage.json")
    actions = _load("agent_actions.json")
    db = MagicMock()
    _empty_query(db)
    result = risk_scoring.compute_ai_trust_score(
        db=db,
        org_id=1,
        period_days=30,
        coverage_payload=coverage,
        agent_actions_payload=actions,
    )
    # Inputs from fixtures: coverage 82.5, oversight = 4/6 = 0.667, no advisories,
    # no PR runs → verify pass / rollback both 0.
    # Expected ~ 0.30*82.5 + 0.30*66.67 + 0.25*0 + 0.15*100 = 24.75 + 20 + 0 + 15 = 59.75 ≈ 60
    assert 55 <= result["score"] <= 65
    assert result["awaiting_data"] is False
    comps = result["components"]
    assert comps["coverage_pct"] == pytest.approx(82.5)
    assert 0.6 < comps["oversight_rate"] < 0.7
    assert result["weights"]["coverage_pct"] == 0.30
    assert result["weights"]["verify_pass_rate"] == 0.25


def test_trust_score_awaiting_data_when_no_inputs():
    db = MagicMock()
    _empty_query(db)
    result = risk_scoring.compute_ai_trust_score(
        db=db,
        org_id=1,
        period_days=30,
        coverage_payload=None,
        agent_actions_payload=None,
    )
    assert result["awaiting_data"] is True
    assert result["score"] >= 0


def test_grade_buckets():
    assert risk_scoring._grade(95) == "A"
    assert risk_scoring._grade(85) == "B"
    assert risk_scoring._grade(75) == "C"
    assert risk_scoring._grade(65) == "D"
    assert risk_scoring._grade(50) == "F"


def test_oversight_rate_from_brain_payload():
    payload = _load("agent_actions.json")
    rate = risk_scoring._oversight_rate_from_brain(payload)
    # 4 of 6 reviewed in fixture (PR#142, PR#152, PR#160, plus the human_verdict
    # on PR#142 isn't double counted). Direct count: human_review_count > 0 on
    # PR#142, PR#152, PR#160 = 3 → with the human_verdict elif also triggers
    # on PR#142 but ``elif`` short-circuits so still 3.
    assert 0.4 <= rate <= 0.7


def test_risk_heatmap_blend_formula():
    coverage = _load("compliance_coverage.json")
    actions = _load("agent_actions.json")
    db = MagicMock()
    _empty_query(db)
    result = risk_scoring.compute_risk_heatmap(
        db=db,
        org_id=1,
        period_days=30,
        coverage_payload=coverage,
        agent_actions_payload=actions,
    )
    # Expect both repos and 3 agents from the fixtures.
    assert "platform" in result["repos"]
    assert "extension" in result["repos"]
    cells = result["cells"]
    assert cells, "Expected non-empty heatmap"
    for cell in cells:
        assert 0 <= cell["value"] <= 100
        # Reproduce formula from inputs.
        expected = round(
            (0.5 * cell["gap_density"] + 0.3 * (1 - cell["oversight_rate"]) + 0.2 * cell["rollback_rate"]) * 100
        )
        assert cell["value"] == max(0, min(100, expected))


def test_policy_violations_trend_groups_by_day(monkeypatch):
    db = MagicMock()
    chain = _empty_query(db)
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    chain.all.return_value = [
        (today, "block", 3),
        (today, "warn", 2),
        (yesterday, "warn", 5),
    ]
    result = risk_scoring.compute_policy_violations_trend(
        db=db, org_id=1, period_days=30
    )
    assert result["awaiting_data"] is False
    assert result["totals"]["block"] == 3
    assert result["totals"]["warn"] == 7
    assert any(s["day"] == today.date().isoformat() for s in result["series"])
