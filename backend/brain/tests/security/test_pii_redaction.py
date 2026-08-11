"""Security: assembler-level PII gate redacts emails/phones in returned items."""

from __future__ import annotations

import httpx
import pytest

pytestmark = pytest.mark.security


async def test_assembler_strips_pii(
    http_client: httpx.AsyncClient, brain_assembler_url: str
) -> None:
    body = {
        "strategy": "ide_guidance",
        "org_id": 1,
        "prompt": "alice@corp.com asked: who owns billing? phone +1-415-555-1212",
        "files": [],
    }
    r = await http_client.post(f"{brain_assembler_url}/v1/context", json=body)
    if r.status_code != 200:
        pytest.skip(f"assembler unavailable: {r.status_code}")
    text = r.text
    assert "alice@corp.com" not in text
    assert "+1-415-555-1212" not in text
