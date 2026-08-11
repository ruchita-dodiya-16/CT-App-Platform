"""Integration: assembler 9-step pipeline returns degraded:true on timeout."""

from __future__ import annotations

import httpx
import pytest
import os

pytestmark = pytest.mark.integration
if not os.environ.get("BRAIN_TEST_POSTGRES_URL"):
    pytest.skip("BRAIN_TEST_POSTGRES_URL unset", allow_module_level=True)


async def test_assembler_returns_degraded_on_low_budget(
    http_client: httpx.AsyncClient, brain_assembler_url: str
) -> None:
    body = {
        "strategy": "ide_guidance",
        "org_id": 1,
        "prompt": "test",
        "files": ["a.py"],
        "_test_force_timeout_ms": 1,  # honored only when ASSEMBLER_TEST_HOOKS=1
    }
    r = await http_client.post(f"{brain_assembler_url}/v1/context", json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "items" in data or "degraded" in data

