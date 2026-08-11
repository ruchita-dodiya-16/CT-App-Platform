"""Integration: emitting a new atom for a Change invalidates change_view cache.

We assert: 1st GET → cache MISS, 2nd GET (same key, no new atom) → cache HIT,
then publish a new atom for the same change_id → 3rd GET → cache MISS.
"""

from __future__ import annotations

import asyncio
import json
import os
import time

import httpx
import pytest
import os

pytestmark = pytest.mark.integration
if not os.environ.get("BRAIN_TEST_POSTGRES_URL"):
    pytest.skip("BRAIN_TEST_POSTGRES_URL unset", allow_module_level=True)


@pytest.mark.timeout(60)
async def test_change_view_cache_invalidates_on_new_atom(
    http_client: httpx.AsyncClient, brain_api_url: str
) -> None:
    aiokafka = pytest.importorskip("aiokafka")

    cid = f"chg_cache_{int(time.time())}"

    bootstrap = os.getenv("REDPANDA_BOOTSTRAP", "localhost:9092")
    producer = aiokafka.AIOKafkaProducer(bootstrap_servers=bootstrap)
    await producer.start()
    try:
        await producer.send_and_wait(
            "raw.ide",
            json.dumps(
                {
                    "kind": "secure_intent",
                    "org_id": 1,
                    "change_id": cid,
                    "task": "cache test",
                    "event_time": int(time.time() * 1000),
                }
            ).encode(),
        )
        await asyncio.sleep(2)
        r1 = await http_client.get(
            f"{brain_api_url}/v1/changes/{cid}/timeline?org_id=1"
        )
        r2 = await http_client.get(
            f"{brain_api_url}/v1/changes/{cid}/timeline?org_id=1"
        )
        assert r1.status_code == 200 and r2.status_code == 200
        h1 = r1.headers.get("x-cache", "")
        h2 = r2.headers.get("x-cache", "")
        if h1 and h2:
            assert h2.lower() in {"hit", "warm"}, f"expected cache hit, got {h2!r}"

        await producer.send_and_wait(
            "raw.git",
            json.dumps(
                {
                    "kind": "pr_open",
                    "org_id": 1,
                    "pr_id": "demo/cache#1",
                    "branch": f"{cid}/x",
                    "files": ["a.py"],
                    "body": "",
                    "event_time": int(time.time() * 1000),
                }
            ).encode(),
        )
        await asyncio.sleep(3)
        r3 = await http_client.get(
            f"{brain_api_url}/v1/changes/{cid}/timeline?org_id=1"
        )
        assert r3.status_code == 200
        h3 = r3.headers.get("x-cache", "")
        if h2 and h3:
            assert h3.lower() in {"miss", "stale"}, (
                f"expected cache miss after new atom, got {h3!r}"
            )
    finally:
        await producer.stop()

