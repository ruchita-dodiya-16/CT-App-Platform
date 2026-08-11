"""readiness_explain strategy unit tests."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest

from brain_assembler.strategies.readiness_explain import (
    ReadinessExplainInput,
    degraded_null_narrative,
)
from brain_core.atoms.readiness import ReadinessReason, ReadinessSnapshotPayload
from linkers.readiness_scorer import DEFAULT_WEIGHTS

def _snapshot() -> ReadinessSnapshotPayload:
    return ReadinessSnapshotPayload(
        score=70,
        score_unit=0.70,
        band="warn",
        confidence=0.75,
        components=dict.fromkeys(DEFAULT_WEIGHTS, 0.7),
        weights=dict(DEFAULT_WEIGHTS),
        weights_version="prs_v2",
        sample_sizes=dict.fromkeys(DEFAULT_WEIGHTS, 1),
        freshness=dict.fromkeys(DEFAULT_WEIGHTS, 1.0),
        presence=dict.fromkeys(DEFAULT_WEIGHTS, True),
        reasons=[
            ReadinessReason(
                code="human_review_coverage_low",
                severity="medium",
                polarity="negative",
                weight_contrib=0.04,
                evidence="Low review coverage.",
            )
        ],
        evidence_atom_ids=["atm_a"],
        computed_at=datetime.now(UTC),
    )


def test_degraded_null_narrative_preserves_top_reasons() -> None:
    inp = ReadinessExplainInput(org_id=1, change_id="chg_1", snapshot=_snapshot())
    out = degraded_null_narrative(inp, reason="llm_timeout")
    assert out.narrative is None
    assert out.degraded is True
    assert out.degraded_reason == "llm_timeout"
    assert len(out.top_reasons) == 1


@pytest.mark.asyncio
async def test_run_degrades_when_llm_unavailable() -> None:
    from brain_assembler.strategies.readiness_explain import run

    inp = ReadinessExplainInput(org_id=1, change_id="chg_1", snapshot=_snapshot())
    with patch(
        "brain_assembler.strategies.readiness_explain.gcr_loop",
        new=AsyncMock(side_effect=OSError("dns failed")),
    ):
        out = await run(inp, llm_client=AsyncMock())
    assert out.narrative is None
    assert out.degraded is True
    assert out.degraded_reason == "llm_unavailable"
