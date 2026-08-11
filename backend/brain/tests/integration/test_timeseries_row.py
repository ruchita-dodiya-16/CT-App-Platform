import os
import pytest
from unittest.mock import AsyncMock
from datetime import datetime, UTC
from linkers.change_edge_linker import ChangeEdgeLinker

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.requires_postgres,
    pytest.mark.requires_neo4j
]

@pytest.fixture
def pg_client():
    return AsyncMock()

@pytest.fixture
def neo_client():
    mock = AsyncMock()
    mock.run.return_value = [{"n_plan_total": 1, "n_plan_pass": 1, "repo_ci_enabled": False}]
    return mock

async def test_recompute_inserts_one_timeseries_row_with_denorms(pg_client, neo_client):
    """
    T-008: test_recompute_inserts_one_timeseries_row_with_denorms
    """
    if not os.environ.get("BRAIN_TEST_POSTGRES_URL"):
        pytest.skip("BRAIN_TEST_POSTGRES_URL unset")

    linker = ChangeEdgeLinker()
    linker._fetch_prior_snapshot = AsyncMock(return_value=None)
    linker._fetch_change_metadata = AsyncMock(return_value={"target_branch": "main", "affected_services": ["svc_1"]})
    linker._debounced = AsyncMock(return_value=False)
    linker._emit_snapshot = AsyncMock()
    linker._write_cache = AsyncMock()

    res = await linker._recompute_readiness(
        "ch_1", 1,
        triggering_atom_id="atm_1",
        triggering_event_kind="atom_event",
        event_time=datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC),
        neo_client=neo_client,
        pg_client=pg_client,
        now_fn=lambda: datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC)
    )

    calls = pg_client.acquire.return_value.__aenter__.return_value.execute.call_args_list
    assert len(calls) == 1
    query = calls[0][0][0]
    assert "INSERT INTO readiness_timeseries" in query
    args = calls[0][0][1:]
    # Check that denorms like release_window_id, service_id are in args
    assert "main-2026-W21" in args # 2026-05-18 is week 21
    assert "svc_1" in args


async def test_persist_timeseries_coerces_int_project_id_to_text(pg_client, neo_client):
    """Regression: change atoms carry project_id as int (the platform's
    integer Project PK). readiness_timeseries.project_id is TEXT, and asyncpg
    refuses to implicit-cast int → text on parameter binding — so the insert
    would raise DataError and silently drop the row, leaving the read-side
    /v2/projects/{id}/readiness query empty.

    Assert that the linker coerces the int to str before binding.
    """
    linker = ChangeEdgeLinker()
    linker._fetch_prior_snapshot = AsyncMock(return_value=None)
    linker._fetch_change_metadata = AsyncMock(
        return_value={
            "target_branch": "main",
            "affected_services": ["svc_1"],
            # Mirror what brain reads back from the Change atom payload: the
            # platform passes project_id as int; Neo4j JSON round-trip
            # preserves the type.
            "project_id": 8,
            "repo_full_name": "yashshah-ct/user-service",
            "pr_number": 7,
        }
    )
    linker._debounced = AsyncMock(return_value=False)
    linker._emit_snapshot = AsyncMock()
    linker._write_cache = AsyncMock()
    linker._persist_change_rollup = AsyncMock()

    await linker._recompute_readiness(
        "ch_1", 1,
        triggering_atom_id="atm_1",
        triggering_event_kind="atom_event",
        event_time=datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC),
        neo_client=neo_client,
        pg_client=pg_client,
        now_fn=lambda: datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC),
    )

    calls = pg_client.acquire.return_value.__aenter__.return_value.execute.call_args_list
    insert_call = next(c for c in calls if "INSERT INTO readiness_timeseries" in c[0][0])
    args = insert_call[0][1:]
    assert "8" in args, "project_id should be bound as the string '8'"
    assert 8 not in args, "project_id must not be bound as the int 8 (TEXT column)"
    assert "yashshah-ct/user-service" in args
    assert 7 in args, "pr_number should be bound as int 7 (INTEGER column)"
