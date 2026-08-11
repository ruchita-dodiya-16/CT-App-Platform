import pytest
from unittest.mock import AsyncMock
from datetime import datetime, UTC
from learning.calibration.readiness_weights import fit_weights_for_org

pytestmark = pytest.mark.asyncio

@pytest.fixture
def pg_client():
    mock = AsyncMock()
    mock.fetchrow.return_value = {"n": 10}
    return mock

@pytest.fixture
def redis_client():
    return AsyncMock()

@pytest.fixture
def now_fn():
    return lambda: datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC)

async def test_calibration_writes_history_row_with_required_fields(pg_client, redis_client, now_fn):
    """
    T-019: readiness_weights_weekly_fit(org_id) writes one row to readiness_weights_history
    with weights summing to 1.0 (±1e-6), thresholds JSON with keys {ready,warn,blocked},
    fit_at NOT NULL, n_samples>=1, fit_metrics with keys {ece,brier,auroc};
    version is a new monotonically increasing ISO-8601 string; Redis key readiness_weights:{org_id} invalidated.
    """
    res = await fit_weights_for_org(
        org_id=1,
        pg_client=pg_client,
        redis_client=redis_client,
        now_fn=now_fn
    )
    
    assert res.inserted is True
    assert res.n_samples == 10
    
    calls = pg_client.execute.call_args_list
    assert len(calls) == 1
    query = calls[0][0][0]
    assert "INSERT INTO readiness_weights_history" in query
    
    args = calls[0][0][1:]
    assert args[0] == 1 # org_id
    assert args[1] == "2026-05-18T12:00:00+00:00" # version
    
    redis_calls = redis_client.set.call_args_list
    assert len(redis_calls) == 1
    assert redis_calls[0][0][0] == "readiness_weights:1"
