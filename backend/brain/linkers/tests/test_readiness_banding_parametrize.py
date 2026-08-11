"""Parametrized banding and post-banding downgrade rules."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from linkers.readiness_scorer import NeoRollup, _band, score_components, DEFAULT_WEIGHTS


@pytest.mark.parametrize(
    ("score", "confidence", "has_critical", "expected"),
    [
        (85, 0.7, False, "ready"),
        (80, 0.6, False, "ready"),
        (79, 0.7, False, "warn"),
        (75, 0.7, False, "warn"),
        (60, 0.7, False, "warn"),
        (59, 0.7, False, "blocked"),
        (85, 0.25, False, "blocked"),
        (85, 0.5, False, "warn"),
        (85, 0.7, True, "blocked"),
        (100, 1.0, False, "ready"),
        (0, 0.0, False, "blocked"),
    ],
)
def test_band_matrix(score: int, confidence: float, has_critical: bool, expected: str) -> None:
    assert _band(score, confidence, has_critical) == expected


def test_tier0_autonomous_emits_critical_and_blocks() -> None:
    result = score_components(
        NeoRollup(
            change_id="ch_tier0",
            org_id=1,
            n_plan_total=1,
            n_plan_pass=1,
            repo_ci_enabled=True,
            n_ci_runs=1,
            sum_passed=1,
            sum_total=1,
            n_actions=1,
            n_reviewed=1,
            criticality="tier_0",
            criticality_present=True,
            agent_kind="cursor",
            human_in_the_loop=False,
            plan_last_event_at=datetime.now(UTC),
            ci_last_event_at=datetime.now(UTC),
            review_last_event_at=datetime.now(UTC),
            service_last_event_at=datetime.now(UTC),
        ),
        weights=DEFAULT_WEIGHTS,
        weights_version="prs_v2",
        now=datetime.now(UTC),
    )
    assert result.band == "blocked"
    assert any(r.code == "tier0_autonomous_block" and r.severity == "critical" for r in result.reasons)


def test_human_author_agent_track_neutral_prior() -> None:
    result = score_components(
        NeoRollup(
            change_id="ch_human",
            org_id=1,
            agent_kind="human",
            plan_last_event_at=datetime.now(UTC),
        ),
        weights=DEFAULT_WEIGHTS,
        weights_version="prs_v2",
        now=datetime.now(UTC),
    )
    assert result.components.agent_track == 1.0
    assert result.presence["agent_track"] is True


def test_multiple_rollbacks_force_warn_even_with_high_score() -> None:
    result = score_components(
        NeoRollup(
            change_id="ch_rb",
            org_id=1,
            n_plan_total=10,
            n_plan_pass=10,
            repo_ci_enabled=False,
            n_ci_runs=0,
            n_actions=10,
            n_reviewed=10,
            n_rollbacks_window=2,
            criticality="tier_3",
            criticality_present=True,
            plan_last_event_at=datetime.now(UTC),
            review_last_event_at=datetime.now(UTC),
            rollback_last_event_at=datetime.now(UTC),
            service_last_event_at=datetime.now(UTC),
        ),
        weights=DEFAULT_WEIGHTS,
        weights_version="prs_v2",
        now=datetime.now(UTC),
    )
    assert result.score >= 80
    assert result.band == "warn"
