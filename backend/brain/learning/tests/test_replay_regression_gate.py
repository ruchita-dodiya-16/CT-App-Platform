import pytest
from unittest.mock import AsyncMock
from datetime import datetime, UTC
from learning.calibration.readiness_weights import fit_weights_for_org, CalibrationReplayReport

pytestmark = pytest.mark.asyncio

@pytest.fixture
def pg_client():
    mock = AsyncMock()
    mock.fetchrow.return_value = {"n": 10}
    return mock

@pytest.fixture
def now_fn():
    return lambda: datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC)

async def test_calibration_rolls_back_on_replay_regression(pg_client, now_fn):
    """
    T-027: If candidate weights produce replay precision/recall below DESIGN §17.1 thresholds
    (precision<0.70 or recall<0.60), the calibration job aborts the version bump: no new row in
    readiness_weights_history, the prior version remains the head, and
    brain_readiness_degraded_total{reason='calibration_regression'} is incremented.
    """
    def failing_replay_runner(org_id, weights, version):
        return CalibrationReplayReport(precision=0.65, recall=0.55, metrics={})
        
    res = await fit_weights_for_org(
        org_id=1,
        pg_client=pg_client,
        now_fn=now_fn,
        replay_runner=failing_replay_runner
    )
    
    assert res.inserted is False
    assert pg_client.execute.call_count == 0 # no insert
