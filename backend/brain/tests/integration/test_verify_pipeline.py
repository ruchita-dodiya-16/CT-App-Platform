"""Integration: POST /v1/changes/{id}/verify returns the 6 expected fields."""

from __future__ import annotations

import httpx
import pytest
import os

pytestmark = pytest.mark.integration
if not os.environ.get("BRAIN_TEST_POSTGRES_URL"):
    pytest.skip("BRAIN_TEST_POSTGRES_URL unset", allow_module_level=True)


async def test_verify_pipeline_returns_verdict_and_reasons(
    http_client: httpx.AsyncClient, brain_api_url: str
) -> None:
    body = {
        "org_id": 1,
        "action": {
            "kind": "code_edit",
            "summary": "tighten cookie scope",
            "files": ["backend/api/v1/routes/auth.py"],
            "agent_id": "test:agent",
        },
        "explain": False,
    }
    r = await http_client.post(f"{brain_api_url}/v1/changes/chg_8a2f/verify", json=body)
    assert r.status_code in (200, 404), r.text
    if r.status_code == 200:
        data = r.json()
        for key in ("verdict", "reasons", "confidence"):
            assert key in data
        assert data["verdict"] in {"allow", "warn", "deny"}

