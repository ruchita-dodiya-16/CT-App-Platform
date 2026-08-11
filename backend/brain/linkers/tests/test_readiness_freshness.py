"""Freshness decay and agent-track shrink for low verification counts."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from linkers.readiness_scorer import FRESHNESS_HALF_LIFE_S, NeoRollup, _freshness, score_components, DEFAULT_WEIGHTS


def test_freshness_is_half_when_age_equals_half_life_times_ln2() -> None:
    now = datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC)
    age_s = FRESHNESS_HALF_LIFE_S * math.log(2)
    last = now - timedelta(seconds=age_s)
    value = _freshness(now, last)
    assert abs(value - 0.5) < 0.02


def test_freshness_is_one_when_event_is_now() -> None:
    now = datetime.now(UTC)
    assert _freshness(now, now) == 1.0


def test_new_agent_shrinks_agent_track_freshness() -> None:
    now = datetime.now(UTC)
    result = score_components(
        NeoRollup(
            change_id="ch_new_agent",
            org_id=1,
            agent_kind="cursor",
            n_agent_verifications=3,
            n_block_verifications=0,
            agent_last_event_at=now,
        ),
        weights=DEFAULT_WEIGHTS,
        weights_version="prs_v2",
        now=now,
    )
    assert result.freshness["agent_track"] < 1.0
    assert any(r.code == "ai_generated_no_track_record" for r in result.reasons)
