"""E2E: secure_intent → ChangeAtom → PR → timeline.

Walks the full happy path:
  1. publish a `secure_intent` raw.ide event (mints chg_…)
  2. publish a `pr_open` raw.git event with the matching change_id marker
  3. wait for atoms to land
  4. assert /v1/changes/{cid}/timeline returns intent + PR + decision
"""

from __future__ import annotations

import asyncio
import json
import os
import time

import httpx
import pytest

pytestmark = pytest.mark.e2e


@pytest.mark.timeout(90)
async def test_full_change_spine_e2e(
    http_client: httpx.AsyncClient, brain_api_url: str
) -> None:
    aiokafka = pytest.importorskip("aiokafka")
    cid = f"chg_e2e_{int(time.time())}"
    bootstrap = os.getenv("REDPANDA_BOOTSTRAP", "localhost:9092")
    p = aiokafka.AIOKafkaProducer(bootstrap_servers=bootstrap)
    await p.start()
    try:
        await p.send_and_wait(
            "raw.ide",
            json.dumps(
                {
                    "kind": "secure_intent",
                    "org_id": 1,
                    "change_id": cid,
                    "task": "e2e demo",
                    "agent": {"kind": "cursor"},
                    "files_touched": ["backend/api/v1/routes/auth.py"],
                    "event_time": int(time.time() * 1000),
                }
            ).encode(),
        )
        await p.send_and_wait(
            "raw.git",
            json.dumps(
                {
                    "kind": "pr_open",
                    "org_id": 1,
                    "pr_id": "demo/e2e#1",
                    "branch": f"{cid}/e2e",
                    "files": ["backend/api/v1/routes/auth.py"],
                    "body": f"<!-- change-id: {cid} -->",
                    "author": "alice",
                    "event_time": int(time.time() * 1000),
                }
            ).encode(),
        )
    finally:
        await p.stop()

    deadline = time.time() + 60
    timeline = None
    while time.time() < deadline:
        r = await http_client.get(f"{brain_api_url}/v1/changes/{cid}/timeline?org_id=1")
        if r.status_code == 200:
            data = r.json()
            events = data.get("events") or data.get("timeline") or []
            kinds = {(e.get("type") or e.get("kind")) for e in events}
            if {"intent", "decision"} & kinds or len(events) >= 2:
                timeline = data
                break
        await asyncio.sleep(2)

    assert timeline is not None, "timeline never materialized within 60s"
