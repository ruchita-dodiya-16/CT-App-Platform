"""Integration: Redpanda → extractor → Neo4j round-trip.

Publishes a synthetic raw.git event, waits up to 10s for the
corresponding atom (with stamped change_id) to land in Neo4j.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

import pytest
import os

pytestmark = pytest.mark.integration
if not os.environ.get("BRAIN_TEST_POSTGRES_URL"):
    pytest.skip("BRAIN_TEST_POSTGRES_URL unset", allow_module_level=True)


@pytest.mark.timeout(30)
async def test_raw_git_event_lands_with_change_id() -> None:
    aiokafka = pytest.importorskip("aiokafka")
    neo4j_mod = pytest.importorskip("neo4j")

    bootstrap = os.getenv("REDPANDA_BOOTSTRAP", "localhost:9092")
    producer = aiokafka.AIOKafkaProducer(bootstrap_servers=bootstrap)
    await producer.start()
    payload: dict[str, Any] = {
        "kind": "pr_open",
        "org_id": 1,
        "pr_id": "demo/it#100",
        "branch": "chg_itroundtrip/test",
        "files": ["a.py"],
        "body": "<!-- change-id: chg_itroundtrip -->",
        "event_time": int(time.time() * 1000),
    }
    try:
        await producer.send_and_wait("raw.git", json.dumps(payload).encode())
    finally:
        await producer.stop()

    driver = neo4j_mod.AsyncGraphDatabase.driver(
        os.getenv("NEO4J_URI", "bolt://localhost:7687"),
        auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD", "neo4jpw")),
    )
    deadline = time.time() + 20
    found = False
    while time.time() < deadline and not found:
        async with driver.session() as s:
            res = await s.run(
                "MATCH (a {org_id:1, change_id:'chg_itroundtrip'}) RETURN count(a) AS n"
            )
            rec = await res.single()
            if rec and rec["n"]:
                found = True
                break
        await asyncio.sleep(0.5)
    await driver.close()
    assert found, (
        "extractor did not land an atom with change_id chg_itroundtrip within 20s"
    )

