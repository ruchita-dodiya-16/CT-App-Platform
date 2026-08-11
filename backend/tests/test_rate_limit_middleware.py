"""
Unit tests for the rate-limit middleware and its helper utilities.

These tests run against the middleware directly (not through the full ASGI
stack) so rate limiting can be enabled without affecting other test suites.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v1.middleware.rate_limit import (
    SKIP_PATHS,
    RateLimitMiddleware,
    _client_ip,
    _extract_user_id,
)

# ---------------------------------------------------------------------------
# _extract_user_id
# ---------------------------------------------------------------------------


class TestExtractUserId:
    def _make_request(self, auth_header: str | None = None) -> MagicMock:
        req = MagicMock()
        headers = {}
        if auth_header is not None:
            headers["Authorization"] = auth_header
        req.headers = headers
        return req

    def _make_token(self, sub: str | None = "42") -> str:
        from core.config import get_settings

        settings = get_settings()
        payload = {"sub": sub} if sub is not None else {}
        return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)

    def test_no_auth_header_returns_none(self):
        req = self._make_request()
        assert _extract_user_id(req) is None

    def test_non_bearer_returns_none(self):
        req = self._make_request("Basic abc123")
        assert _extract_user_id(req) is None

    def test_valid_token_returns_user_id(self):
        token = self._make_token("42")
        req = self._make_request(f"Bearer {token}")
        uid = _extract_user_id(req)
        assert uid == 42

    def test_token_without_sub_returns_none(self):
        token = self._make_token(sub=None)
        req = self._make_request(f"Bearer {token}")
        assert _extract_user_id(req) is None

    def test_invalid_token_returns_none(self):
        req = self._make_request("Bearer not.a.jwt")
        assert _extract_user_id(req) is None

    def test_wrong_secret_returns_none(self):
        from core.config import get_settings

        settings = get_settings()
        bad_token = jwt.encode({"sub": "42"}, "definitely_wrong_secret", algorithm="HS256")
        req = self._make_request(f"Bearer {bad_token}")
        assert _extract_user_id(req) is None

    def test_non_integer_sub_returns_none(self):
        from core.config import get_settings

        settings = get_settings()
        token = jwt.encode({"sub": "not-an-int"}, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
        req = self._make_request(f"Bearer {token}")
        assert _extract_user_id(req) is None


# ---------------------------------------------------------------------------
# _client_ip
# ---------------------------------------------------------------------------


class TestClientIp:
    def _make_request(
        self,
        x_forwarded_for: str | None = None,
        x_real_ip: str | None = None,
        client_host: str | None = None,
    ) -> MagicMock:
        req = MagicMock()
        headers: dict[str, str] = {}
        if x_forwarded_for is not None:
            headers["X-Forwarded-For"] = x_forwarded_for
        if x_real_ip is not None:
            headers["X-Real-IP"] = x_real_ip
        req.headers = headers
        if client_host is not None:
            req.client = MagicMock(host=client_host)
        else:
            req.client = None
        return req

    def test_x_forwarded_for_single(self):
        req = self._make_request(x_forwarded_for="1.2.3.4")
        assert _client_ip(req) == "1.2.3.4"

    def test_x_forwarded_for_multiple_returns_first(self):
        req = self._make_request(x_forwarded_for="1.2.3.4, 5.6.7.8, 9.10.11.12")
        assert _client_ip(req) == "1.2.3.4"

    def test_x_real_ip_used_when_no_forwarded(self):
        req = self._make_request(x_real_ip="10.0.0.1")
        assert _client_ip(req) == "10.0.0.1"

    def test_direct_client_host_fallback(self):
        req = self._make_request(client_host="192.168.1.100")
        assert _client_ip(req) == "192.168.1.100"

    def test_no_headers_no_client_returns_unknown(self):
        req = self._make_request()
        assert _client_ip(req) == "unknown"

    def test_forwarded_for_takes_priority_over_real_ip(self):
        req = self._make_request(x_forwarded_for="1.1.1.1", x_real_ip="2.2.2.2")
        assert _client_ip(req) == "1.1.1.1"


# ---------------------------------------------------------------------------
# RateLimitMiddleware._should_skip
# ---------------------------------------------------------------------------


class TestShouldSkip:
    def _middleware(self) -> RateLimitMiddleware:
        app = FastAPI()
        return RateLimitMiddleware(app)

    def test_health_path_is_skipped(self):
        mw = self._middleware()
        assert mw._should_skip("/health") is True

    def test_docs_path_is_skipped(self):
        mw = self._middleware()
        assert mw._should_skip("/docs") is True

    def test_openapi_path_is_skipped(self):
        mw = self._middleware()
        assert mw._should_skip("/openapi.json") is True

    def test_ws_prefix_is_skipped(self):
        mw = self._middleware()
        assert mw._should_skip("/ws/some/path") is True

    def test_api_path_is_not_skipped(self):
        mw = self._middleware()
        assert mw._should_skip("/v1/auth/login") is False

    def test_custom_skip_paths(self):
        app = FastAPI()
        mw = RateLimitMiddleware(app, skip_paths={"/custom"})
        assert mw._should_skip("/custom") is True
        assert mw._should_skip("/health") is False


# ---------------------------------------------------------------------------
# RateLimitMiddleware.dispatch — via TestClient
# ---------------------------------------------------------------------------


def _build_test_app(enabled: bool = True) -> FastAPI:
    """Build a minimal FastAPI app with the rate limit middleware."""
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, enabled=enabled)

    @app.get("/ping")
    def ping():
        return {"ok": True}

    @app.get("/health")
    def health():
        return {"ok": True}

    return app


class TestDispatch:
    def test_disabled_middleware_passes_through(self):
        app = _build_test_app(enabled=False)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/ping")
        assert resp.status_code == 200

    def test_skip_path_bypasses_rate_limit(self):
        with patch(
            "api.v1.middleware.rate_limit.RateLimitService.check_rate_limit",
            return_value=(
                True,
                {"limit": 100, "remaining": 99, "reset_at": 9999, "retry_after": 0, "limit_type": "identity"},
            ),
        ):
            app = _build_test_app(enabled=True)
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.get("/health")
        assert resp.status_code == 200

    def test_allowed_request_adds_ratelimit_headers(self):
        info = {
            "limit": 100,
            "remaining": 75,
            "reset_at": 9999999,
            "retry_after": 0,
            "limit_type": "identity",
        }
        with patch(
            "api.v1.middleware.rate_limit.RateLimitService.check_rate_limit",
            return_value=(True, info),
        ):
            app = _build_test_app(enabled=True)
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.get("/ping")
        assert resp.status_code == 200
        assert resp.headers.get("X-RateLimit-Limit") == "100"
        assert resp.headers.get("X-RateLimit-Remaining") == "75"

    def test_rate_limited_request_returns_429(self):
        info = {
            "limit": 20,
            "remaining": 0,
            "reset_at": 9999999,
            "retry_after": 60,
            "limit_type": "identity",
        }
        with patch(
            "api.v1.middleware.rate_limit.RateLimitService.check_rate_limit",
            return_value=(False, info),
        ):
            app = _build_test_app(enabled=True)
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.get("/ping")
        assert resp.status_code == 429
        assert "Too many requests" in resp.json()["detail"]
        assert resp.headers.get("Retry-After") == "60"

    def test_authenticated_user_id_extracted_from_jwt(self):
        from core.config import get_settings

        settings = get_settings()
        info = {
            "limit": 100,
            "remaining": 99,
            "reset_at": 9999,
            "retry_after": 0,
            "limit_type": "identity",
        }
        token = jwt.encode({"sub": "7"}, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
        calls = []

        def fake_check(path, user_id, client_ip, increment):
            calls.append({"user_id": user_id, "client_ip": client_ip})
            return True, info

        with patch(
            "api.v1.middleware.rate_limit.RateLimitService.check_rate_limit",
            side_effect=fake_check,
        ):
            app = _build_test_app(enabled=True)
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.get("/ping", headers={"Authorization": f"Bearer {token}"})

        assert resp.status_code == 200
        assert calls[0]["user_id"] == 7
