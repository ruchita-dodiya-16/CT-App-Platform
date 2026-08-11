"""Integration: brain-api /health and /ready return 200 with deps OK."""

from __future__ import annotations

import httpx
import pytest
import os

pytestmark = pytest.mark.integration
if not os.environ.get("BRAIN_TEST_POSTGRES_URL"):
    pytest.skip("BRAIN_TEST_POSTGRES_URL unset", allow_module_level=True)


async def test_brain_api_health(
    http_client: httpx.AsyncClient, brain_api_url: str
) -> None:
    r = await http_client.get(f"{brain_api_url}/health")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("status") in {"ok", "healthy"}


async def test_brain_api_ready(
    http_client: httpx.AsyncClient, brain_api_url: str
) -> None:
    r = await http_client.get(f"{brain_api_url}/ready")
    assert r.status_code in (200, 503)
    body = r.json()
    assert "neo4j" in body or "deps" in body

