"""Tests for the read-path Brain proxy.

Covers token minting (claim shape, secret selection, role mapping),
header sanitisation (no token smuggling), path safety (path traversal
rejection), and the forwarding contract (status code passthrough,
timeout/network-error mapping, body + query-string preservation).
"""

from __future__ import annotations

import base64
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import jwt
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import FastAPI, HTTPException
from starlette.requests import Request
from starlette.testclient import TestClient

from services.brain_bridge.read_proxy import (
    _build_forward_headers,
    _build_response_headers,
    _path_is_safe,
    _platform_role_to_brain_role,
    build_user_access_context,
    mint_user_brain_jwt,
    proxy_to_brain,
)


# ── Fixtures ───────────────────────────────────────────────────────────


def _settings(**overrides):
    base = SimpleNamespace(
        BRAIN_API_URL="http://brain-api:8080",
        BRAIN_API_TIMEOUT_SECONDS=5.0,
        BRAIN_API_VERIFY_TLS=True,
        BRAIN_API_REQUIRE_HTTPS_IN_PROD=True,
        BRAIN_API_USER_JWT_SECRET="test-secret-32-chars-min-zzzzzzzz",
        BRAIN_API_USER_JWT_ALGORITHM="HS256",
        BRAIN_API_USER_JWT_AUDIENCE="cognitivtrust-platform",
        BRAIN_API_USER_JWT_ISSUER="cognitivtrust-platform",
        BRAIN_API_USER_JWT_TTL_SECONDS=300,
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return base


def _user(**overrides):
    return {
        "id": 7,
        "email": "alice@example.com",
        "is_active": True,
        "org_id": 42,
        "org_role": "MEMBER",
        **overrides,
    }


# ── Token minting ──────────────────────────────────────────────────────


def test_mint_jwt_round_trips_with_brain_api_secret():
    s = _settings()
    token, exp = mint_user_brain_jwt(user=_user(), settings=s)

    decoded = jwt.decode(
        token,
        s.BRAIN_API_USER_JWT_SECRET,
        algorithms=[s.BRAIN_API_USER_JWT_ALGORITHM],
        audience=s.BRAIN_API_USER_JWT_AUDIENCE,
        issuer=s.BRAIN_API_USER_JWT_ISSUER,
    )
    assert decoded["sub"] == "7"
    assert decoded["org_id"] == 42
    assert decoded["role"] == "member"
    assert decoded["aud"] == s.BRAIN_API_USER_JWT_AUDIENCE
    assert decoded["iss"] == s.BRAIN_API_USER_JWT_ISSUER
    assert decoded["exp"] == exp
    assert "jti" in decoded


def test_mint_jwt_raises_when_secret_missing():
    s = _settings(BRAIN_API_USER_JWT_SECRET="")
    with pytest.raises(HTTPException) as exc:
        mint_user_brain_jwt(user=_user(), settings=s)
    assert exc.value.status_code == 500


def test_mint_jwt_requires_org_context():
    s = _settings()
    with pytest.raises(HTTPException) as exc:
        mint_user_brain_jwt(user=_user(org_id=None), settings=s)
    assert exc.value.status_code == 403


def test_mint_jwt_requires_user_id():
    s = _settings()
    with pytest.raises(HTTPException) as exc:
        mint_user_brain_jwt(user=_user(id=None), settings=s)
    assert exc.value.status_code == 403


def test_mint_jwt_clamps_short_ttl_to_minimum():
    """TTL below 60s would let clock skew expire tokens before they reach
    brain-api; the minter clamps to 60s."""
    s = _settings(BRAIN_API_USER_JWT_TTL_SECONDS=10)
    _, exp = mint_user_brain_jwt(user=_user(), settings=s)
    import time as _t
    assert exp - int(_t.time()) >= 60


# ── Role mapping ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "platform_role,is_platform_admin,expected",
    [
        ("OWNER", False, "member"),
        ("owner", False, "member"),
        ("ADMIN", False, "member"),
        ("admin", False, "member"),
        ("MEMBER", False, "member"),
        ("VIEWER", False, "member"),
        ("", False, "member"),
        (None, False, "member"),
        ("ANYTHING_ELSE", False, "member"),
        ("owner", True, "admin"),
    ],
)
def test_role_collapses_to_brain_api_enum(platform_role, is_platform_admin, expected):
    assert _platform_role_to_brain_role(platform_role, is_platform_admin=is_platform_admin) == expected


def test_mint_jwt_platform_admin_maps_to_brain_admin():
    s = _settings()
    token, _ = mint_user_brain_jwt(
        user=_user(org_role="owner", roles=["CTAdmin"], platform_role="CTAdmin"),
        settings=s,
    )
    decoded = jwt.decode(
        token,
        s.BRAIN_API_USER_JWT_SECRET,
        algorithms=[s.BRAIN_API_USER_JWT_ALGORITHM],
        audience=s.BRAIN_API_USER_JWT_AUDIENCE,
        issuer=s.BRAIN_API_USER_JWT_ISSUER,
    )
    assert decoded["role"] == "admin"


def _decode_access_context_header(value: str) -> dict:
    padded = value + ("=" * (-len(value) % 4))
    return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))


def test_build_user_access_context_uses_brain_role_and_repo_claims():
    ctx = build_user_access_context(
        _user(
            org_role="OWNER",
            repo_scopes=["acme/api"],
            repo_access_mode="allowlist",
            permissions={"prs": ["read"]},
        )
    )

    assert ctx["org_id"] == 42
    assert ctx["user_id"] == 7
    assert ctx["sub"] == "7"
    assert ctx["role"] == "member"
    assert ctx["org_role"] == "OWNER"
    assert ctx["repo_scopes"] == ["acme/api"]
    assert ctx["repo_access_mode"] == "allowlist"
    assert ctx["permissions"] == {"prs": ["read"]}


def test_build_user_access_context_platform_admin_maps_to_brain_admin():
    ctx = build_user_access_context(
        _user(org_role="member", roles=["CTAdmin"], platform_role="CTAdmin")
    )

    assert ctx["role"] == "admin"


# ── Path safety ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path",
    [
        "changes",
        "projects/42/readiness",
        "projects/42/readiness/changes",
        "prs/presentation",
    ],
)
def test_safe_paths_accepted(path):
    assert _path_is_safe(path)


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/changes",
        "//evil.com/x",
        "https://evil.com/x",
        "../v1/admin/connectors",
        "projects/../v1/admin/connectors",
        "projects//42",
        ".",
        "..",
    ],
)
def test_unsafe_paths_rejected(path):
    assert not _path_is_safe(path)


# ── Header handling ────────────────────────────────────────────────────


def _request_with_headers(headers: dict[str, str]) -> Request:
    """Build a minimal Starlette Request for header-shaping tests."""
    encoded = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/v2/changes",
        "headers": encoded,
        "query_string": b"",
        "raw_path": b"/v2/changes",
    }
    return Request(scope)


def test_forward_headers_strips_inbound_authorization():
    """The platform Authorization header must NEVER reach brain-api —
    we mint our own. If we leaked the platform token, brain-api would
    reject it (different secret) AND we'd be sending a higher-privilege
    token to a downstream service, which violates least privilege."""
    req = _request_with_headers({
        "authorization": "Bearer platform-token-must-not-leak",
        "content-type": "application/json",
        "x-request-id": "req-123",
    })
    sent = _build_forward_headers(req, brain_jwt="brain-token")

    assert sent["Authorization"] == "Bearer brain-token"
    assert "platform-token-must-not-leak" not in str(sent)
    assert sent["content-type"] == "application/json"
    assert sent["X-Request-ID"] == "req-123"


def test_forward_headers_drops_unlisted_headers():
    req = _request_with_headers({
        "host": "evil.example.com",
        "cookie": "session=abc",
        "x-forwarded-for": "1.2.3.4",
        "content-type": "application/json",
    })
    sent = _build_forward_headers(req, brain_jwt="brain-token")
    keys_lower = {k.lower() for k in sent}
    assert "host" not in keys_lower
    assert "cookie" not in keys_lower
    assert "x-forwarded-for" not in keys_lower
    assert "content-type" in keys_lower


def test_forward_headers_generates_request_id_when_missing():
    req = _request_with_headers({"content-type": "application/json"})
    sent = _build_forward_headers(req, brain_jwt="brain-token")
    assert "X-Request-ID" in sent
    assert len(sent["X-Request-ID"]) > 0


def test_forward_headers_adds_brain_access_context():
    req = _request_with_headers({
        "authorization": "Bearer platform-token-must-not-leak",
        "x-request-id": "req-123",
    })
    access_context = build_user_access_context(_user())

    sent = _build_forward_headers(req, brain_jwt="brain-token", access_context=access_context)

    assert sent["Authorization"] == "Bearer brain-token"
    assert sent["X-Request-ID"] == "req-123"
    assert _decode_access_context_header(sent["X-Brain-Access-Context"]) == access_context


def test_response_headers_strip_hop_by_hop():
    response = httpx.Response(
        status_code=200,
        headers={
            "content-type": "application/json",
            "content-length": "42",
            "transfer-encoding": "chunked",
            "x-trace-id": "abc",
        },
        content=b'{"ok":true}',
    )
    out = _build_response_headers(response)
    keys_lower = {k.lower() for k in out}
    assert "content-length" not in keys_lower
    assert "transfer-encoding" not in keys_lower
    assert out["content-type"] == "application/json"
    assert out["x-trace-id"] == "abc"


# ── End-to-end forwarding ──────────────────────────────────────────────


def _make_app(user, settings):
    """Stand up a tiny FastAPI app with the proxy router so we can use
    httpx mocking without spinning up brain-api."""
    from fastapi import APIRouter, Depends, Request, Response

    from services.brain_bridge.read_proxy import proxy_to_brain

    app = FastAPI()
    router = APIRouter(prefix="/v2")

    @router.api_route("/{path:path}", methods=["GET", "POST"])
    async def proxy(path: str, request: Request) -> Response:
        return await proxy_to_brain(
            request=request,
            user=user,
            target_subpath=path,
            settings=settings,
        )

    app.include_router(router)
    return app


def test_proxy_forwards_status_body_and_query_params():
    s = _settings()
    user = _user()
    app = _make_app(user, s)
    client = TestClient(app)

    captured = {}

    async def fake_request(self, *, method, url, params, content, headers):
        captured["method"] = method
        captured["url"] = url
        captured["params"] = list(params)
        captured["headers"] = dict(headers)
        captured["content"] = content
        return httpx.Response(
            status_code=200,
            content=b'{"items":[]}',
            headers={"content-type": "application/json"},
        )

    with patch.object(httpx.AsyncClient, "request", new=fake_request):
        r = client.get("/v2/projects/42/readiness?window=14d&debug=1")

    assert r.status_code == 200
    assert r.json() == {"items": []}
    assert captured["method"] == "GET"
    assert captured["url"] == "http://brain-api:8080/v2/projects/42/readiness"
    assert ("window", "14d") in captured["params"]
    assert ("debug", "1") in captured["params"]
    # Ensure the minted JWT (not the platform token, which we never
    # supplied) was sent.
    auth = captured["headers"]["Authorization"]
    assert auth.startswith("Bearer ")
    decoded = jwt.decode(
        auth.removeprefix("Bearer "),
        s.BRAIN_API_USER_JWT_SECRET,
        algorithms=[s.BRAIN_API_USER_JWT_ALGORITHM],
        audience=s.BRAIN_API_USER_JWT_AUDIENCE,
        issuer=s.BRAIN_API_USER_JWT_ISSUER,
    )
    assert decoded["org_id"] == user["org_id"]
    access_context = _decode_access_context_header(captured["headers"]["X-Brain-Access-Context"])
    assert access_context["org_id"] == user["org_id"]
    assert access_context["sub"] == str(user["id"])
    assert access_context["role"] == "member"


def test_proxy_passes_through_brain_status_codes():
    s = _settings()
    app = _make_app(_user(), s)
    client = TestClient(app)

    async def fake_request(self, **kwargs):
        return httpx.Response(status_code=404, content=b'{"detail":"not found"}', headers={"content-type": "application/json"})

    with patch.object(httpx.AsyncClient, "request", new=fake_request):
        r = client.get("/v2/projects/missing/readiness")
    assert r.status_code == 404
    assert r.json() == {"detail": "not found"}


def test_proxy_returns_504_on_timeout():
    s = _settings()
    app = _make_app(_user(), s)
    client = TestClient(app)

    async def fake_request(self, **kwargs):
        raise httpx.ReadTimeout("timed out")

    with patch.object(httpx.AsyncClient, "request", new=fake_request):
        r = client.get("/v2/changes")
    assert r.status_code == 504


def test_proxy_returns_502_on_network_error():
    s = _settings()
    app = _make_app(_user(), s)
    client = TestClient(app)

    async def fake_request(self, **kwargs):
        raise httpx.ConnectError("connection refused")

    with patch.object(httpx.AsyncClient, "request", new=fake_request):
        r = client.get("/v2/changes")
    assert r.status_code == 502


def test_proxy_forwards_post_body():
    s = _settings()
    app = _make_app(_user(), s)
    client = TestClient(app)

    captured_body = {}

    async def fake_request(self, *, method, url, params, content, headers):
        captured_body["content"] = content
        captured_body["method"] = method
        return httpx.Response(status_code=200, content=b"{}", headers={"content-type": "application/json"})

    with patch.object(httpx.AsyncClient, "request", new=fake_request):
        r = client.post(
            "/v2/prs/presentation",
            json={"snapshot_atom_id": "atom_1"},
        )
    assert r.status_code == 200
    assert captured_body["method"] == "POST"
    assert b"snapshot_atom_id" in captured_body["content"]


def test_proxy_rejects_path_traversal_attempts():
    """Even if the router were misconfigured, the forwarder must refuse
    path-escaping attempts as a defence-in-depth."""
    from starlette.requests import Request

    s = _settings()
    user = _user()

    encoded = [(b"content-type", b"application/json")]
    req = Request({
        "type": "http", "method": "GET",
        "path": "/v2/something",
        "headers": encoded, "query_string": b"",
        "raw_path": b"/v2/something",
    })

    import asyncio
    with pytest.raises(HTTPException) as exc:
        asyncio.get_event_loop().run_until_complete(
            proxy_to_brain(request=req, user=user, target_subpath="../v1/admin/connectors", settings=s)
        )
    assert exc.value.status_code == 400
