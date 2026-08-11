"""Unit tests for ChangeEdgeLinker readiness recompute (mocked IO)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from linkers.change_edge_linker import ChangeEdgeLinker
from brain_core.atoms.readiness import ReadinessSnapshotPayload
from linkers.readiness_scorer import DEFAULT_WEIGHTS, ReadinessComponents, ReadinessResult

_PRESENCE = dict.fromkeys(DEFAULT_WEIGHTS, True)


def _fake_result() -> ReadinessResult:
    return ReadinessResult(
        score=73,
        score_unit=0.73,
        band="warn",
        confidence=0.78,
        components=ReadinessComponents(
            plan_check=0.8,
            ci=0.9,
            risk=0.9,
            human_review=0.6,
            precedent=0.8,
            rollback=0.7,
            antipattern=0.7,
            service_crit=0.5,
            agent_track=0.4,
            sample_sizes={"n_plan_checks": 1},
        ),
        weights=dict(DEFAULT_WEIGHTS),
        weights_version="prs_v2",
        freshness=dict.fromkeys(DEFAULT_WEIGHTS, 1.0),
        presence=_PRESENCE,
        reasons=[],
        contradictions=[],
        precedent_change_ids=[],
        evidence_atom_ids=[],
        evidence_atom_ids_truncated=False,
        evidence_atom_count=0,
        missing_signals=[],
        degraded=False,
        compute_latency_ms=5,
    )


@pytest.mark.asyncio
async def test_recompute_readiness_persists_snapshot_and_emits() -> None:
    linker = ChangeEdgeLinker()
    neo = AsyncMock()
    neo.run.return_value = []
    neo.write.return_value = 1
    redis = AsyncMock()
    redis.set = AsyncMock(return_value=True)
    producer = AsyncMock()
    event_time = datetime(2026, 5, 15, 10, 4, 11, tzinfo=UTC)

    computed = datetime(2026, 5, 15, 10, 4, 12, tzinfo=UTC)
    snapshot_payload = MagicMock(spec=ReadinessSnapshotPayload)
    snapshot_payload.score = 73
    snapshot_payload.band = "warn"
    snapshot_payload.components = dict.fromkeys(DEFAULT_WEIGHTS, 0.7)
    snapshot_payload.weights = dict(DEFAULT_WEIGHTS)
    snapshot_payload.weights_version = "prs_v2"
    snapshot_payload.sample_sizes = {}
    snapshot_payload.freshness = dict.fromkeys(DEFAULT_WEIGHTS, 1.0)
    snapshot_payload.presence = dict.fromkeys(DEFAULT_WEIGHTS, True)
    snapshot_payload.missing_signals = []
    snapshot_payload.reasons = []
    snapshot_payload.contradictions = []
    snapshot_payload.precedents = []
    snapshot_payload.evidence_atom_ids = []
    snapshot_payload.degraded = False
    snapshot_payload.degraded_reason = None
    snapshot_payload.compute_latency_ms = 5
    snapshot_payload.computed_at = computed
    snapshot_payload.snapshot_atom_id = "atm_readiness_test"
    snapshot_payload.triggering_atom_id = "atm_trig"
    snapshot_payload.triggering_event_kind = "atom_event"
    snapshot_payload.supersedes = None
    snapshot_atom = MagicMock()
    snapshot_atom.payload = snapshot_payload
    snapshot_atom.org_id = 42
    snapshot_atom.change_id = "chg_demo"
    snapshot_atom.event_time = event_time
    snapshot_atom.ingest_time = computed
    snapshot_atom.valid_from = event_time
    snapshot_atom.valid_to = None
    snapshot_atom.id = "atm_readiness_test"
    snapshot_atom.model_dump = MagicMock(return_value={"id": "atm_readiness_test", "org_id": 42})

    persist_ts = AsyncMock()
    write_cache = AsyncMock()
    with (
        patch(
            "linkers.change_edge_linker.compute_for_change",
            new=AsyncMock(return_value=_fake_result()),
        ),
        patch("linkers.change_edge_linker.neo.write", new=AsyncMock(return_value=1)),
        patch.object(linker, "_build_snapshot_atom", return_value=snapshot_atom),
        patch.object(linker, "_persist_timeseries", persist_ts),
        patch.object(linker, "_write_cache", write_cache),
    ):
        snapshot = await linker._recompute_readiness(  # noqa: SLF001
            "chg_demo",
            42,
            triggering_atom_id="atm_trig",
            triggering_event_kind="atom_event",
            event_time=event_time,
            weights_loader=lambda _org: (dict(DEFAULT_WEIGHTS), "prs_v2"),
            neo_client=neo,
            redis_client=redis,
            redpanda_producer=producer,
            now_fn=lambda: computed,
        )

    assert snapshot is not None
    assert snapshot.payload.score == 73
    assert snapshot.payload.band == "warn"
    assert snapshot.change_id == "chg_demo"
    producer.emit.assert_called_once()
    persist_ts.assert_awaited_once()
    write_cache.assert_awaited_once()
    redis.set.assert_awaited_once()
    assert redis.set.await_args.args[0].startswith("brain:readiness:debounce:42:chg_demo")


@pytest.mark.asyncio
async def test_admin_recompute_debounce_returns_none() -> None:
    linker = ChangeEdgeLinker()
    redis = AsyncMock()
    redis.set = AsyncMock(return_value=False)

    with patch("linkers.change_edge_linker.compute_for_change", new=AsyncMock()):
        result = await linker._recompute_readiness(  # noqa: SLF001
            "chg_demo",
            42,
            triggering_atom_id="admin",
            triggering_event_kind="admin_recompute",
            event_time=datetime.now(UTC),
            redis_client=redis,
        )

    assert result is None


def test_build_snapshot_atom_keeps_typed_payload() -> None:
    linker = ChangeEdgeLinker()
    event_time = datetime(2026, 5, 15, 10, 4, 11, tzinfo=UTC)
    computed = datetime(2026, 5, 15, 10, 4, 12, tzinfo=UTC)

    snapshot = linker._build_snapshot_atom(  # noqa: SLF001
        result=_fake_result(),
        change_id="chg_demo",
        org_id=42,
        event_time=event_time,
        computed_at=computed,
        snapshot_atom_id="atm_readiness_test",
        triggering_atom_id="atm_trig",
        triggering_event_kind="admin_recompute",
        prior=None,
    )

    assert isinstance(snapshot.payload, ReadinessSnapshotPayload)
    assert snapshot.payload.computed_at == computed
