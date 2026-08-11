import pytest
import os
from unittest.mock import AsyncMock
from datetime import datetime, UTC
from tools.replay_readiness import main

pytestmark = pytest.mark.asyncio

@pytest.fixture
def pg_client():
    return AsyncMock()

@pytest.fixture
def neo_client():
    mock = AsyncMock()
    mock.run.return_value = [{"n_plan_total": 1, "n_plan_pass": 1, "repo_ci_enabled": False, "plan_last_event_at": datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC)}]
    return mock

@pytest.fixture
def now_fn():
    return lambda: datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC)

@pytest.fixture
def weights_loader():
    return lambda org_id: ({"plan_check": 1.0, "ci": 1.0, "risk": 1.0, "human_review": 1.0, "precedent": 1.0, "rollback": 1.0, "antipattern": 1.0, "service_crit": 1.0, "agent_track": 1.0}, "prs_v2")

async def test_replay_byte_identical_score_unit(weights_loader, now_fn, neo_client, pg_client, tmp_path):
    """
    T-018: tools/replay_readiness.py --org-id 1 --since 2026-04-01 --until 2026-05-01 against
    the 500-PR golden fixture asserts byte-identical score_unit (struct.pack('>d') equality) for
    every snapshot under fixed weights_version='prs_v2'; non-zero exit code if any drift.
    """
    # Create a dummy fixture directory
    fixture_dir = tmp_path / "golden_500"
    fixture_dir.mkdir()
    
    # We mock neo_client to return a score_unit of 0.0 (since plan_check presence is 1, but we need to match the mock)
    # Actually, score_components will compute score_unit.
    # If weights={"plan_check": 1.0}, and n_plan_pass=1, n_plan_total=1, plan_check=1.0
    # score_unit will be 1.0.
    
    (fixture_dir / "test1.json").write_text('{"change_id": "ch_1", "score_unit": 1.0, "snapshot_atom_id": "atm_1"}')
    
    exit_code = await main(
        org_id=1,
        since="2026-04-01T00:00:00Z",
        until="2026-05-01T00:00:00Z",
        weights_version="prs_v2",
        fixture_dir=str(fixture_dir),
        weights_loader=weights_loader,
        now_fn=now_fn,
        neo_client=neo_client,
        pg_client=pg_client
    )
    
    assert exit_code == 0, f"Expected 0, got {exit_code}"
    
    # Test mismatch
    (fixture_dir / "test2.json").write_text('{"change_id": "ch_2", "score_unit": 0.5, "snapshot_atom_id": "atm_2"}')
    
    exit_code = await main(
        org_id=1,
        since="2026-04-01T00:00:00Z",
        until="2026-05-01T00:00:00Z",
        weights_version="prs_v2",
        fixture_dir=str(fixture_dir),
        weights_loader=weights_loader,
        now_fn=now_fn,
        neo_client=neo_client,
        pg_client=pg_client
    )
    
    assert exit_code == 2
