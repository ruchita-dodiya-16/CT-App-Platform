from __future__ import annotations

import pytest

from linkers.readiness_scorer import compute_for_change


class _CapturingNeoClient:
    def __init__(self) -> None:
        self.cypher: str | None = None

    async def run(self, cypher: str, params: dict[str, object]) -> list[dict[str, object]]:
        self.cypher = cypher
        return [{}]


@pytest.mark.asyncio
async def test_compute_for_change_uses_valid_list_max_cypher() -> None:
    client = _CapturingNeoClient()

    await compute_for_change("chg_test", 1, neo_client=client)

    assert client.cypher is not None
    assert "max(p IN plans | p.event_time)" not in client.cypher
    assert "apoc.coll.max([p IN plans" in client.cypher
