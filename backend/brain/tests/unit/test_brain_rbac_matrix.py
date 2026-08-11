import hashlib
import hmac
import json
import os
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "api"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "core"))

brain_core_stub = types.ModuleType("brain_core")
brain_core_errors_stub = types.ModuleType("brain_core.errors")
brain_core_errors_stub.TenantIsolationError = RuntimeError
sys.modules.setdefault("brain_core", brain_core_stub)
sys.modules.setdefault("brain_core.errors", brain_core_errors_stub)

from services.brain_bridge.client import BrainAccessContext, BrainBridgeClient


def _settings():
    return SimpleNamespace(
        BRAIN_INGEST_SHARED_SECRET_CURRENT="secret",
        BRAIN_INGEST_PRODUCER_ID="backend",
    )


def _expected_signature(headers: httpx.Headers, *, secret: str = "secret") -> str:
    payload = ".".join(
        [
            headers["x-brain-timestamp"],
            headers["x-brain-producer"],
            headers["x-brain-content-sha256"],
            headers.get("x-brain-access-context", ""),
        ]
    ).rstrip(".")
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


@pytest.mark.asyncio
async def test_bridge_post_embeds_access_context_in_signed_body():
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = request.headers
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(200, json={"ok": True})

    client = BrainBridgeClient(base_url="http://brain-api")
    await client._client.aclose()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    ctx = BrainAccessContext(
        org_id=7,
        user_id=11,
        role="member",
        repo_scopes=["acme/api"],
        repo_access_mode="allowlist",
        channel_scopes=["C1"],
        channel_access_mode="allowlist",
        permissions={"governance": ["read"]},
    )

    with (
        patch("services.brain_bridge.client.get_settings", return_value=_settings()),
        patch("services.brain_bridge.client.get_service_jwt", return_value="svc.jwt"),
    ):
        result = await client.post("/v1/search", {"org_id": 7, "query": "risk"}, access_context=ctx)

    await client.aclose()
    assert result == {"ok": True}
    headers = captured["headers"]
    body = captured["body"]
    assert body["_access_context"]["org_id"] == 7
    assert body["_access_context"]["repo_access_mode"] == "allowlist"
    assert headers["authorization"] == "Bearer svc.jwt"
    assert headers["x-brain-content-sha256"] == hashlib.sha256(
        json.dumps(body, separators=(",", ":"), sort_keys=True, default=str).encode()
    ).hexdigest()
    assert headers["x-brain-signature"] == _expected_signature(headers)


@pytest.mark.asyncio
async def test_bridge_get_signs_access_context_header():
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = request.headers
        return httpx.Response(200, json={"items": []})

    client = BrainBridgeClient(base_url="http://brain-api")
    await client._client.aclose()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    ctx = BrainAccessContext(
        org_id=7,
        user_id=11,
        role="member",
        permissions={"governance": ["read"]},
    )

    with (
        patch("services.brain_bridge.client.get_settings", return_value=_settings()),
        patch("services.brain_bridge.client.get_service_jwt", return_value="svc.jwt"),
    ):
        result = await client.get("/v1/changes", {"limit": 1}, access_context=ctx)

    await client.aclose()
    assert result == {"items": []}
    headers = captured["headers"]
    assert headers["x-brain-access-context"]
    assert headers["x-brain-content-sha256"] == hashlib.sha256(b"").hexdigest()
    assert headers["x-brain-signature"] == _expected_signature(headers)


def test_brain_rbac_repo_and_channel_filters():
    from brain_api.dependencies.auth import BrainAccessContext as ApiAccessContext
    from brain_api.governance.rbac import (
        maybe_enforce_channel_scope,
        maybe_enforce_repo_scope,
    )

    ctx = ApiAccessContext(
        org_id=7,
        user_id=11,
        role="member",
        repo_scopes=["acme/api"],
        repo_access_mode="allowlist",
        channel_scopes=["C1"],
        channel_access_mode="allowlist",
        permissions={"governance": ["read"]},
    )
    cypher = "MATCH (n:Atom) WHERE n.org_id = $org_id RETURN n {.*} AS atom"

    cypher, params = maybe_enforce_repo_scope(cypher, ctx)
    cypher, channel_params = maybe_enforce_channel_scope(cypher, ctx)
    params.update(channel_params)

    assert "n.repo IN $allowed_repos" in cypher
    assert "n.channel_id IN $allowed_channels" in cypher
    assert params["allowed_repos"] == ["acme/api"]
    assert params["allowed_channels"] == ["C1"]


def test_brain_rbac_empty_repo_allowlist_filters_to_no_rows():
    from brain_api.dependencies.auth import BrainAccessContext as ApiAccessContext
    from brain_api.governance.rbac import maybe_enforce_repo_scope, require_repo_access
    from fastapi import HTTPException

    ctx = ApiAccessContext(
        org_id=7,
        user_id=11,
        role="member",
        repo_scopes=[],
        repo_access_mode="allowlist",
        permissions={"governance": ["read"]},
    )
    cypher = "MATCH (n:Atom) WHERE n.org_id = $org_id RETURN n {.*} AS atom"

    scoped, params = maybe_enforce_repo_scope(cypher, ctx)

    assert "n.repo IN $allowed_repos" in scoped
    assert params["allowed_repos"] == []
    with pytest.raises(HTTPException) as denied:
        require_repo_access(ctx, "acme/api")
    assert denied.value.status_code == 403


def test_brain_rbac_permission_and_cross_org_denials():
    from fastapi import HTTPException

    from brain_api.dependencies.auth import (
        BrainAccessContext as ApiAccessContext,
        require_access,
        require_org_access,
    )

    ctx = ApiAccessContext(
        org_id=7,
        user_id=11,
        role="member",
        permissions={"governance": ["read"]},
    )

    with pytest.raises(HTTPException) as cross_org:
        require_org_access(ctx, 8)
    assert cross_org.value.status_code == 403

    with pytest.raises(HTTPException) as denied:
        require_access(ctx, "governance", "analyze")
    assert denied.value.status_code == 403


def test_unsigned_brain_request_is_rejected():
    from fastapi import HTTPException

    from brain_api.security import verify_service_request

    request = SimpleNamespace(headers={})
    with pytest.raises(HTTPException) as exc:
        verify_service_request(request, b"{}")
    assert exc.value.status_code == 401
