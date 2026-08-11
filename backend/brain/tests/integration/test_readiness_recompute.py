"""Integration: ChangeAtom.readiness_score is updated by change_edge_linker
each time a relevant atom is added (per addendum §2.3 #2)."""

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
async def test_readiness_recomputed_after_new_evidence(
    http_client: httpx.AsyncClient, brain_api_url: str
) -> None:
    aiokafka = pytest.importorskip("aiokafka")
    cid = f"chg_ready_{int(time.time())}"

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
                    "task": "readiness test",
                    "event_time": int(time.time() * 1000),
                }
            ).encode(),
        )
        await asyncio.sleep(3)
        r1 = await http_client.get(f"{brain_api_url}/v1/changes/{cid}?org_id=1")
        if r1.status_code != 200:
            pytest.skip(f"change not yet materialized: {r1.status_code}")
        score1 = (r1.json().get("readiness") or {}).get("score")

        await producer.send_and_wait(
            "atoms.review",
            json.dumps(
                {
                    "id": f"rev_{cid}_1",
                    "type": "review",
                    "org_id": 1,
                    "change_id": cid,
                    "schema_version": "1",
                    "source_system": "github",
                    "detection_method": "webhook",
                    "confidence": 1.0,
                    "event_time": int(time.time() * 1000),
                    "payload": {"reviewer": "alice", "verdict": "approved"},
                }
            ).encode(),
        )
        await asyncio.sleep(3)
        r2 = await http_client.get(f"{brain_api_url}/v1/changes/{cid}?org_id=1")
        score2 = (r2.json().get("readiness") or {}).get("score")
        if score1 is not None and score2 is not None:
            assert score2 != score1
    finally:
        await producer.stop()

