import os
import pytest
import os
from unittest.mock import AsyncMock
from datetime import datetime, UTC
from linkers.change_edge_linker import ChangeEdgeLinker

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.requires_postgres,
    pytest.mark.requires_redis
]

@pytest.fixture
def pg_client():
    return AsyncMock()

@pytest.fixture
def redis_client():
    return AsyncMock()

@pytest.fixture
def now_fn():
    return lambda: datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC)

async def test_recompute_sets_redis_with_weights_version_marker(redis_client, now_fn, pg_client):
    """
    T-009: test_recompute_sets_redis_with_weights_version_marker
    """
    if not os.environ.get("BRAIN_TEST_REDIS_URL"):
        pytest.skip("BRAIN_TEST_REDIS_URL unset")
        
    linker = ChangeEdgeLinker()
    linker._fetch_prior_snapshot = AsyncMock(return_value=None)
    linker._fetch_change_metadata = AsyncMock(return_value={})
    linker._debounced = AsyncMock(return_value=False)
    linker._emit_snapshot = AsyncMock()
    
    neo_client = AsyncMock()
    neo_client.run.return_value = [{"n_plan_total": 1, "n_plan_pass": 1, "repo_ci_enabled": False}]
    
    res = await linker._recompute_readiness(
        "ch_1", 1,
        triggering_atom_id="atm_1",
        triggering_event_kind="atom_event",
        event_time=datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC),
        neo_client=neo_client,
        pg_client=pg_client,
        redis_client=redis_client,
        now_fn=now_fn
    )
    
    calls = redis_client.set.call_args_list
    assert len(calls) >= 1
    # Find the call setting the readiness cache
    cache_call = next(c for c in calls if "readiness:1:ch_1" in c[0][0])
    assert "prs_v2" in cache_call[0][1]

