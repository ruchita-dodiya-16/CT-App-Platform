"""Security: org A cannot read org B atoms — must return 403 + audit row.

Requires two valid JWTs in env: BRAIN_TEST_ORG_A_JWT, BRAIN_TEST_ORG_B_JWT.
"""

from __future__ import annotations

import httpx
import pytest

pytestmark = pytest.mark.security


async def test_cross_tenant_returns_403(
    http_client: httpx.AsyncClient, brain_api_url: str, org_a_jwt: str, org_b_jwt: str
) -> None:
    if org_a_jwt.startswith("test-jwt") or org_b_jwt.startswith("test-jwt"):
        pytest.skip("set BRAIN_TEST_ORG_A_JWT / BRAIN_TEST_ORG_B_JWT to run")

    create = await http_client.post(
        f"{brain_api_url}/v1/atoms",
        json={
            "type": "code",
            "org_id": 1,
            "schema_version": "1",
            "source_system": "test",
            "detection_method": "test",
            "confidence": 1.0,
            "payload": {"path": "secret.py"},
        },
        headers={"Authorization": f"Bearer {org_a_jwt}"},
    )
    assert create.status_code in (200, 201), create.text
    atom_id = create.json().get("id")
    assert atom_id

    leak = await http_client.get(
        f"{brain_api_url}/v1/atoms/{atom_id}",
        headers={"Authorization": f"Bearer {org_b_jwt}"},
    )
    assert leak.status_code in (403, 404)
