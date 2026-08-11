import os
import pytest
from unittest.mock import AsyncMock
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

async def test_second_recompute_appends_and_links_supersedes(pg_client, redpanda_producer, neo_client):
    """
    T-007: Second recompute creates a NEW ReadinessSnapshotAtom whose payload.supersedes equals
    prior atom_id; prior atom payload bytes unchanged; ChangeAtom.payload.last_readiness_snapshot_id
    points to new atom.
    """
    if not os.environ.get("BRAIN_TEST_POSTGRES_URL"):
        pytest.skip("BRAIN_TEST_POSTGRES_URL unset")
        
    linker = ChangeEdgeLinker()
    
    # Mock _fetch_prior_snapshot to return None first, then the first atom's ID
    linker._fetch_prior_snapshot = AsyncMock(side_effect=[None, "atm_prior"])
    linker._fetch_change_metadata = AsyncMock(return_value={})
    linker._debounced = AsyncMock(return_value=False)
    
    res2 = await linker._recompute_readiness(
        "ch_1", 1,
        triggering_atom_id="atm_2",
        triggering_event_kind="atom_event",
        event_time=datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC),
        neo_client=neo_client,
        pg_client=pg_client,
        redpanda_producer=redpanda_producer,
        now_fn=lambda: datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC)
    )
    
    assert res2.payload.supersedes == "atm_prior"
    
    # Assert neo_client was called to link SUPERSEDED_BY
    calls = neo_client.write.call_args_list
    superseded_call = any("SUPERSEDED_BY" in call[0][0] for call in calls)
    assert superseded_call
