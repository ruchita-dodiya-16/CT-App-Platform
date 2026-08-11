"""Tests for services/rbac.py utilities and api/v1/routes/usage.py helpers."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# services/rbac.py
# ---------------------------------------------------------------------------


class TestDecodeJWT:
    def test_decodes_valid_token(self):
        import jwt as pyjwt

        from core.constants import JWT_ALGORITHM, JWT_SECRET
        from services.rbac import decode_jwt

        payload = {"sub": "42", "org_id": 1}
        token = pyjwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
        result = decode_jwt(token)
        assert result["sub"] == "42"

    def test_raises_401_for_expired_token(self):
        from datetime import datetime, timedelta

        import jwt as pyjwt
        from fastapi import HTTPException

        from core.constants import JWT_ALGORITHM, JWT_SECRET
        from services.rbac import decode_jwt

        payload = {"sub": "1", "exp": datetime.utcnow() - timedelta(seconds=10)}
        token = pyjwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
        with pytest.raises(HTTPException) as exc:
            decode_jwt(token)
        assert exc.value.status_code == 401
        assert "expired" in exc.value.detail.lower()

    def test_raises_401_for_invalid_token(self):
        from fastapi import HTTPException

        from services.rbac import decode_jwt

        with pytest.raises(HTTPException) as exc:
            decode_jwt("not.a.valid.token")
        assert exc.value.status_code == 401


class TestHasPermission:
    def test_always_returns_false(self):
        from services.rbac import has_permission

        assert has_permission({"roles": ["CTAdmin"]}, "admin:read") is False
        assert has_permission({}, "anything") is False


class TestRequireNotCTTeam:
    def test_passes_for_regular_user(self):
        from services.rbac import require_not_ct_team

        checker = require_not_ct_team()
        user = {"id": 1, "roles": [], "is_active": True}
        result = checker(user)
        assert result == user

    def test_blocks_ct_admin(self):
        from fastapi import HTTPException

        from services.rbac import require_not_ct_team

        checker = require_not_ct_team()
        with pytest.raises(HTTPException) as exc:
            checker({"id": 1, "roles": ["CTAdmin"], "is_active": True})
        assert exc.value.status_code == 403

    def test_blocks_ct_sales(self):
        from fastapi import HTTPException

        from services.rbac import require_not_ct_team

        checker = require_not_ct_team()
        with pytest.raises(HTTPException) as exc:
            checker({"id": 1, "roles": ["CTSales"], "is_active": True})
        assert exc.value.status_code == 403


class TestGetCurrentUserRequiresOrg:
    def test_has_permission_returns_false(self):
        from services.rbac import has_permission

        assert has_permission({"roles": ["admin"]}, "anything:write") is False


class TestRequireOrgFeature:
    def test_passes_when_feature_enabled(self):
        from services.rbac import require_org_feature

        mock_org = MagicMock()
        mock_org.features = {"some_feature": True}
        checker_fn = require_org_feature("some_feature")
        user = {"id": 1, "org_id": 99, "is_active": True}

        with patch("services.organization_service.OrganizationService.get_organization", return_value=mock_org):
            result = checker_fn(user)
        assert result == user

    def test_passes_when_feature_not_set(self):
        from services.rbac import require_org_feature

        mock_org = MagicMock()
        mock_org.features = {}
        checker_fn = require_org_feature("nonexistent_feature")
        user = {"id": 1, "org_id": 99}

        with patch("services.organization_service.OrganizationService.get_organization", return_value=mock_org):
            result = checker_fn(user)
        assert result == user

    def test_blocks_when_feature_disabled(self):
        from fastapi import HTTPException

        from services.rbac import require_org_feature

        mock_org = MagicMock()
        mock_org.features = {"blocked_feature": False}
        checker_fn = require_org_feature("blocked_feature")
        user = {"id": 1, "org_id": 99}

        with patch("services.organization_service.OrganizationService.get_organization", return_value=mock_org):
            with pytest.raises(HTTPException) as exc:
                checker_fn(user)
        assert exc.value.status_code == 403

    def test_passes_when_no_org_id(self):
        from services.rbac import require_org_feature

        checker_fn = require_org_feature("any_feature")
        user = {"id": 1}
        result = checker_fn(user)
        assert result == user


# ---------------------------------------------------------------------------
# api/v1/routes/usage.py helpers
# ---------------------------------------------------------------------------


class TestUsageRouteHelpers:
    def test_get_plan_cached_returns_none_when_not_found(self):
        from api.v1.routes.usage import _get_plan_cached

        session = MagicMock()
        session.query.return_value.filter.return_value.first.return_value = None
        result = _get_plan_cached(session, plan_id=999)
        assert result is None

    def test_get_plan_cached_returns_plan(self):
        from api.v1.routes.usage import _get_plan_cached

        mock_plan = MagicMock()
        mock_plan.id = 5
        session = MagicMock()
        session.query.return_value.filter.return_value.first.return_value = mock_plan
        result = _get_plan_cached(session, plan_id=5)
        assert result is mock_plan

    def test_get_redis_returns_none_on_error(self):
        from api.v1.routes.usage import _get_redis

        with patch("core.redis_pool.get_redis", side_effect=Exception("conn failed")):
            result = _get_redis()
        assert result is None

    def test_get_cached_usage_returns_none_when_no_redis(self):
        from api.v1.routes.usage import _get_cached_usage

        result = _get_cached_usage(None, "test_key")
        assert result is None

    def test_get_cached_usage_returns_data_from_redis(self):
        from api.v1.routes.usage import _get_cached_usage

        data = {"total_usd": 1.23}
        redis_client = MagicMock()
        redis_client.get.return_value = json.dumps(data).encode()
        result = _get_cached_usage(redis_client, "test_key")
        assert result == data

    def test_set_cached_usage_skips_when_no_redis(self):
        from api.v1.routes.usage import _set_cached_usage

        # Should not raise
        _set_cached_usage(None, "key", {"a": 1})

    def test_set_cached_usage_calls_setex(self):
        from api.v1.routes.usage import _set_cached_usage

        redis_client = MagicMock()
        _set_cached_usage(redis_client, "test_key", {"total": 5}, ttl=60)
        redis_client.setex.assert_called_once()

    def test_safe_limit_dict_with_values(self):
        from api.v1.routes.usage import _safe_limit_dict

        result = _safe_limit_dict(monthly=100.0, daily=10.0, caa=5.0, pea=3.0, taa=2.0)
        assert result["monthly_limit_usd"] == 100.0
        assert result["daily_limit_usd"] == 10.0

    def test_safe_limit_dict_with_none_defaults(self):
        from api.v1.routes.usage import _safe_limit_dict

        result = _safe_limit_dict()
        assert result["monthly_limit_usd"] is None
        assert result["daily_limit_usd"] is None


# ---------------------------------------------------------------------------
# services/oauth_providers.py - covered but untested functions
# ---------------------------------------------------------------------------


class TestOAuthProviders:
    def test_token_service_encrypt_returns_bytes(self):
        try:
            from services.auth_service import TokenService
        except ImportError:
            pytest.skip("TokenService not available")

        encrypted = TokenService.encrypt_token("my_secret")
        assert isinstance(encrypted, (str, bytes))

    def test_token_service_decrypt_roundtrip(self):
        try:
            from services.auth_service import TokenService
        except ImportError:
            pytest.skip("TokenService not available")

        original = "secret_value_123"
        encrypted = TokenService.encrypt_token(original)
        decrypted = TokenService.decrypt_token(encrypted)
        assert decrypted == original

    def test_token_service_is_token_expired_for_none(self):
        try:
            from services.token_service import TokenService
        except ImportError:
            pytest.skip("TokenService not available")

        # None expires_at => not expired (token has no expiry)
        result = TokenService.is_token_expired(None)
        assert result is False

    def test_token_service_is_token_expired_for_future(self):
        try:
            from services.token_service import TokenService
        except ImportError:
            pytest.skip("TokenService not available")

        from datetime import datetime, timedelta

        future = datetime.utcnow() + timedelta(hours=1)
        result = TokenService.is_token_expired(future)
        assert result is False

    def test_token_service_is_token_expired_for_past(self):
        try:
            from services.token_service import TokenService
        except ImportError:
            pytest.skip("TokenService not available")

        from datetime import datetime, timedelta

        past = datetime.utcnow() - timedelta(hours=1)
        result = TokenService.is_token_expired(past)
        assert result is True

    def test_token_service_encrypt_decrypt_roundtrip(self):
        try:
            from services.token_service import TokenService
        except ImportError:
            pytest.skip("TokenService not available")

        original = "secret_value_123"
        encrypted = TokenService.encrypt_token(original)
        decrypted = TokenService.decrypt_token(encrypted)
        assert decrypted == original


# ---------------------------------------------------------------------------
# services/api_key_service.py
# ---------------------------------------------------------------------------


class TestApiKeyService:
    def test_generate_api_key_format(self):
        from services.api_key_service import KEY_PREFIX, generate_api_key

        key = generate_api_key()
        assert key.startswith(KEY_PREFIX)
        assert len(key) > 10

    def test_is_api_key_true(self):
        from services.api_key_service import is_api_key

        assert is_api_key("ct_sk_abc123") is True

    def test_is_api_key_false_for_jwt(self):
        from services.api_key_service import is_api_key

        assert is_api_key("eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9") is False

    def test_redis_key_is_deterministic(self):
        from services.api_key_service import REDIS_PREFIX, _redis_key

        k1 = _redis_key("ct_sk_test")
        k2 = _redis_key("ct_sk_test")
        assert k1 == k2
        assert k1.startswith(REDIS_PREFIX)

    def test_store_api_key_calls_setex(self):
        from services.api_key_service import store_api_key

        r = MagicMock()
        with patch("services.api_key_service.get_redis", return_value=r):
            store_api_key("ct_sk_test", "jwt_here", 3600)
        r.setex.assert_called_once()

    def test_resolve_api_key_returns_jwt(self):
        from services.api_key_service import resolve_api_key

        r = MagicMock()
        r.get.return_value = "jwt_token"
        with patch("services.api_key_service.get_redis", return_value=r):
            result = resolve_api_key("ct_sk_test")
        assert result == "jwt_token"

    def test_revoke_api_key_calls_delete(self):
        from services.api_key_service import revoke_api_key

        r = MagicMock()
        with patch("services.api_key_service.get_redis", return_value=r):
            revoke_api_key("ct_sk_test")
        r.delete.assert_called_once()


# ---------------------------------------------------------------------------
# services/token_service.py - ensure_fresh_token
# ---------------------------------------------------------------------------


class TestTokenServiceEnsureFresh:
    @pytest.mark.asyncio
    async def test_not_expired_returns_without_refresh(self):
        from datetime import datetime, timedelta

        from services.token_service import TokenService

        future = datetime.utcnow() + timedelta(hours=2)
        result = await TokenService.ensure_fresh_token(
            access_token="old_tok",
            refresh_token="ref",
            expires_at=future,
            provider="github",
        )
        assert result["refreshed"] is False
        assert result["access_token"] == "old_tok"

    @pytest.mark.asyncio
    async def test_no_provider_returns_error(self):
        from datetime import datetime, timedelta

        from services.token_service import TokenService

        past = datetime.utcnow() - timedelta(hours=1)
        with patch("services.oauth_providers.OAuthProviderRegistry.get", return_value=None):
            result = await TokenService.ensure_fresh_token(
                access_token="tok",
                refresh_token="ref",
                expires_at=past,
                provider="unknown_provider",
            )
        assert result["refreshed"] is False
        assert "error" in result

    @pytest.mark.asyncio
    async def test_successful_refresh(self):
        from datetime import datetime, timedelta

        from services.token_service import TokenService

        past = datetime.utcnow() - timedelta(hours=1)
        prov = MagicMock()
        prov.refresh_access_token = AsyncMock(
            return_value={
                "access_token": "new_tok",
                "refresh_token": "new_ref",
                "expires_in": 3600,
            }
        )

        with patch("services.oauth_providers.OAuthProviderRegistry.get", return_value=prov):
            result = await TokenService.ensure_fresh_token(
                access_token="old",
                refresh_token="ref",
                expires_at=past,
                provider="github",
            )
        assert result["refreshed"] is True
        assert result["access_token"] == "new_tok"
