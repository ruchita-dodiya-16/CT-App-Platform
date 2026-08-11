import os
import pytest
from unittest.mock import AsyncMock, MagicMock
from datetime import datetime, UTC
from linkers.change_edge_linker import ChangeEdgeLinker

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.requires_postgres,
    pytest.mark.requires_neo4j,
    pytest.mark.requires_redpanda
]

@pytest.fixture
def pg_client():
    return AsyncMock()

@pytest.fixture
def redpanda_producer():
    return AsyncMock()

@pytest.fixture
def neo_client():
    mock = AsyncMock()
    mock.run.return_value = [{"n_plan_total": 1, "n_plan_pass": 1, "repo_ci_enabled": False}]
    return mock

@pytest.fixture
def now_fn():
    return lambda: datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC)

async def test_replayed_atom_event_is_db_noop(pg_client, redpanda_producer, now_fn, neo_client):
    """
    T-006: Re-emitting the same triggering atom event for (change_id, event_time) produces
    the same snapshot_atom_id (ULID derived from (change_id,event_time,weights_version));
    the second INSERT into readiness_timeseries is a no-op (PK conflict, ON CONFLICT DO NOTHING)
    and score_unit is bit-identical.
    """
    if not os.environ.get("BRAIN_TEST_POSTGRES_URL"):
        pytest.skip("BRAIN_TEST_POSTGRES_URL unset")
        
    linker = ChangeEdgeLinker()
    
    # First compute
    res1 = await linker._recompute_readiness(
        "ch_1", 1,
        triggering_atom_id="atm_1",
        triggering_event_kind="atom_event",
        event_time=datetime(2026, 5, 18, 11, 0, 0, tzinfo=UTC),
        neo_client=neo_client,
        pg_client=pg_client,
        redpanda_producer=redpanda_producer,
        now_fn=now_fn
    )
    
    # Second compute with same event_time
    res2 = await linker._recompute_readiness(
        "ch_1", 1,
        triggering_atom_id="atm_1",
        triggering_event_kind="atom_event",
        event_time=datetime(2026, 5, 18, 11, 0, 0, tzinfo=UTC),
        neo_client=neo_client,
        pg_client=pg_client,
        redpanda_producer=redpanda_producer,
        now_fn=now_fn
    )
    
    assert res1.id == res2.id
    assert res1.payload.score_unit == res2.payload.score_unit
    
    # Assert pg_client was called twice, and the query has ON CONFLICT DO NOTHING
    # The actual query string is the first argument to execute
    calls = pg_client.acquire.return_value.__aenter__.return_value.execute.call_args_list
    assert len(calls) >= 2
    assert "ON CONFLICT (snapshot_atom_id, computed_at) DO NOTHING" in calls[0][0][0]
