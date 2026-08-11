"""Tests for services/rate_limit_service.py and services/chat_integration_service.py."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_redis(get_val=None, incr_val=1):
    r = MagicMock()
    r.get.return_value = get_val
    r.incr.return_value = incr_val
    r.expire.return_value = True
    r.set.return_value = True
    r.pipeline.return_value.__enter__ = lambda s: s
    r.pipeline.return_value.__exit__ = MagicMock(return_value=False)
    r.pipeline.return_value.incr.return_value = None
    r.pipeline.return_value.expire.return_value = None
    r.pipeline.return_value.execute.return_value = [1, True]
    return r


# ---------------------------------------------------------------------------
# RateLimitConfig
# ---------------------------------------------------------------------------


class TestRateLimitConfig:
    def test_to_dict_round_trip(self):
        from services.rate_limit_service import RateLimitConfig, RateLimitType

        cfg = RateLimitConfig(
            id=1,
            name="test",
            limit_type=RateLimitType.GLOBAL,
            pattern="",
            requests_per_window=100,
            window_seconds=60,
            enabled=True,
            priority=0,
        )
        d = cfg.to_dict()
        assert d["name"] == "test"
        assert d["limit_type"] == "global"
        assert d["requests_per_window"] == 100

    def test_from_dict_creates_config(self):
        from services.rate_limit_service import RateLimitConfig

        cfg = RateLimitConfig.from_dict(
            {
                "name": "api_limit",
                "limit_type": "prefix",
                "pattern": "/api/",
                "requests_per_window": 50,
                "window_seconds": 30,
                "enabled": True,
                "priority": 10,
            }
        )
        assert cfg.name == "api_limit"
        assert cfg.requests_per_window == 50

    def test_from_dict_handles_defaults(self):
        from services.rate_limit_service import RateLimitConfig

        cfg = RateLimitConfig.from_dict({})
        assert cfg.enabled is True


# ---------------------------------------------------------------------------
# RateLimitService - CRUD operations
# ---------------------------------------------------------------------------


class TestRateLimitServiceCRUD:
    def _mock_redis(self, configs=None):
        import json

        from services.rate_limit_service import RateLimitConfig

        r = _make_redis()
        if configs is not None:
            r.get.return_value = json.dumps([c.to_dict() for c in configs]).encode()
        else:
            r.get.return_value = None
        return r

    def test_get_all_configs_empty(self):
        import services.rate_limit_service as svc_mod
        from services.rate_limit_service import RateLimitService

        r = self._mock_redis(configs=None)
        # Reset cache
        svc_mod._config_cache = {}
        svc_mod._config_cache_time = 0

        with patch("services.rate_limit_service.get_redis", return_value=r):
            result = RateLimitService.get_all_configs()
        assert isinstance(result, list)

    def test_get_all_configs_from_redis(self):
        import services.rate_limit_service as svc_mod
        from services.rate_limit_service import RateLimitConfig, RateLimitService

        svc_mod._config_cache = {}
        svc_mod._config_cache_time = 0

        cfg = RateLimitConfig(name="test", requests_per_window=200)
        r = self._mock_redis(configs=[cfg])

        with patch("services.rate_limit_service.get_redis", return_value=r):
            result = RateLimitService.get_all_configs()
        assert len(result) >= 1

    def test_get_config_by_name_found(self):
        import services.rate_limit_service as svc_mod
        from services.rate_limit_service import RateLimitConfig, RateLimitService

        svc_mod._config_cache = {}
        svc_mod._config_cache_time = 0

        cfg = RateLimitConfig(name="my_rule", requests_per_window=75)
        r = self._mock_redis(configs=[cfg])

        with patch("services.rate_limit_service.get_redis", return_value=r):
            result = RateLimitService.get_config_by_name("my_rule")
        assert result is not None
        assert result["name"] == "my_rule"

    def test_get_config_by_name_not_found(self):
        import services.rate_limit_service as svc_mod
        from services.rate_limit_service import RateLimitConfig, RateLimitService

        svc_mod._config_cache = {}
        svc_mod._config_cache_time = 0

        r = self._mock_redis(configs=[])
        with patch("services.rate_limit_service.get_redis", return_value=r):
            result = RateLimitService.get_config_by_name("nonexistent")
        assert result is None

    def test_create_config_success(self):
        import services.rate_limit_service as svc_mod
        from services.rate_limit_service import RateLimitConfig, RateLimitService

        svc_mod._config_cache = {}
        svc_mod._config_cache_time = 0

        r = self._mock_redis(configs=[])
        with patch("services.rate_limit_service.get_redis", return_value=r):
            result = RateLimitService.create_config(
                {
                    "name": "new_rule",
                    "limit_type": "global",
                    "pattern": "",
                    "requests_per_window": 100,
                    "window_seconds": 60,
                }
            )
        assert result["name"] == "new_rule"

    def test_create_config_duplicate_raises(self):
        import services.rate_limit_service as svc_mod
        from services.rate_limit_service import RateLimitConfig, RateLimitService

        svc_mod._config_cache = {}
        svc_mod._config_cache_time = 0

        cfg = RateLimitConfig(name="existing")
        r = self._mock_redis(configs=[cfg])

        with patch("services.rate_limit_service.get_redis", return_value=r):
            with pytest.raises(ValueError, match="already exists"):
                RateLimitService.create_config({"name": "existing"})

    def test_update_config_found(self):
        import services.rate_limit_service as svc_mod
        from services.rate_limit_service import RateLimitConfig, RateLimitService

        svc_mod._config_cache = {}
        svc_mod._config_cache_time = 0

        cfg = RateLimitConfig(id=1, name="to_update", requests_per_window=10)
        r = self._mock_redis(configs=[cfg])

        with patch("services.rate_limit_service.get_redis", return_value=r):
            result = RateLimitService.update_config(
                "to_update",
                {
                    "requests_per_window": 999,
                    "window_seconds": 60,
                    "limit_type": "global",
                    "pattern": "",
                },
            )
        assert result is not None
        assert result["requests_per_window"] == 999

    def test_update_config_not_found(self):
        import services.rate_limit_service as svc_mod
        from services.rate_limit_service import RateLimitService

        svc_mod._config_cache = {}
        svc_mod._config_cache_time = 0

        r = self._mock_redis(configs=[])
        with patch("services.rate_limit_service.get_redis", return_value=r):
            result = RateLimitService.update_config("missing", {})
        assert result is None

    def test_delete_config_found(self):
        import services.rate_limit_service as svc_mod
        from services.rate_limit_service import RateLimitConfig, RateLimitService

        svc_mod._config_cache = {}
        svc_mod._config_cache_time = 0

        cfg = RateLimitConfig(name="to_delete")
        r = self._mock_redis(configs=[cfg])

        with patch("services.rate_limit_service.get_redis", return_value=r):
            result = RateLimitService.delete_config("to_delete")
        assert result is True

    def test_delete_config_not_found(self):
        import services.rate_limit_service as svc_mod
        from services.rate_limit_service import RateLimitService

        svc_mod._config_cache = {}
        svc_mod._config_cache_time = 0

        r = self._mock_redis(configs=[])
        with patch("services.rate_limit_service.get_redis", return_value=r):
            result = RateLimitService.delete_config("missing")
        assert result is False


# ---------------------------------------------------------------------------
# RateLimitService - pattern matching
# ---------------------------------------------------------------------------


class TestRateLimitMatchPattern:
    def test_global_always_matches(self):
        from services.rate_limit_service import RateLimitConfig, RateLimitService, RateLimitType

        cfg = RateLimitConfig(limit_type=RateLimitType.GLOBAL, pattern="")
        assert RateLimitService._match_pattern("/any/path", cfg) is True

    def test_exact_matches(self):
        from services.rate_limit_service import RateLimitConfig, RateLimitService, RateLimitType

        cfg = RateLimitConfig(limit_type=RateLimitType.EXACT, pattern="/api/v1/foo")
        assert RateLimitService._match_pattern("/api/v1/foo", cfg) is True
        assert RateLimitService._match_pattern("/api/v1/bar", cfg) is False

    def test_prefix_matches(self):
        from services.rate_limit_service import RateLimitConfig, RateLimitService, RateLimitType

        cfg = RateLimitConfig(limit_type=RateLimitType.PREFIX, pattern="/api/")
        assert RateLimitService._match_pattern("/api/v1/test", cfg) is True
        assert RateLimitService._match_pattern("/other/path", cfg) is False

    def test_regex_matches(self):
        from services.rate_limit_service import RateLimitConfig, RateLimitService, RateLimitType

        cfg = RateLimitConfig(limit_type=RateLimitType.REGEX, pattern=r"/api/v\d+/.*")
        assert RateLimitService._match_pattern("/api/v1/users", cfg) is True
        assert RateLimitService._match_pattern("/other/path", cfg) is False

    def test_invalid_regex_returns_false(self):
        from services.rate_limit_service import RateLimitConfig, RateLimitService, RateLimitType

        cfg = RateLimitConfig(limit_type=RateLimitType.REGEX, pattern="[invalid")
        assert RateLimitService._match_pattern("/api/v1", cfg) is False


# ---------------------------------------------------------------------------
# RateLimitService - counter key
# ---------------------------------------------------------------------------


class TestGetCounterKey:
    def test_endpoint_key(self):
        from services.rate_limit_service import RateLimitService

        key = RateLimitService._get_counter_key("endpoint", "/api/v1/test", window_start=200)
        assert "ep" in key
        assert "api_v1_test" in key
        assert "200" in key

    def test_identity_key_with_user_id(self):
        from services.rate_limit_service import RateLimitService

        key = RateLimitService._get_counter_key("identity", "/any", identity="user:42", window_start=300)
        assert "id" in key
        assert "user:42" in key
        assert "300" in key

    def test_identity_key_with_ip(self):
        from services.rate_limit_service import RateLimitService

        key = RateLimitService._get_counter_key("identity", "/api", identity="ip:1.2.3.4", window_start=50)
        assert "id" in key
        assert "ip:1.2.3.4" in key
        assert "50" in key

    def test_unknown_key_type_fallback(self):
        from services.rate_limit_service import RateLimitService

        key = RateLimitService._get_counter_key("unknown_type", "/any", window_start=100)
        assert "unknown" in key
        assert "100" in key


# ---------------------------------------------------------------------------
# ChatIntegrationService
# ---------------------------------------------------------------------------


class TestChatIntegrationServiceDevMode:
    def test_is_dev_mode_with_explicit_env(self):
        from services.chat_integration_service import ChatIntegrationService

        with patch.dict("os.environ", {"CHAT_DEV_MODE": "true"}):
            assert ChatIntegrationService._is_dev_mode() is True

    def test_is_not_dev_mode_in_production(self):
        from services.chat_integration_service import ChatIntegrationService

        # Explicitly override all env vars that _is_dev_mode() inspects so that
        # a local .env with SENTRY_ENVIRONMENT=development doesn't bleed through.
        env = {
            "CHAT_DEV_MODE": "",
            "ENV": "production",
            "ENVIRONMENT": "production",
            "APP_ENV": "production",
            "SENTRY_ENVIRONMENT": "production",
        }
        with patch.dict("os.environ", env, clear=False):
            result = ChatIntegrationService._is_dev_mode()
            assert result is False

    def test_is_dev_mode_from_env_variable(self):
        from services.chat_integration_service import ChatIntegrationService

        with patch.dict("os.environ", {"CHAT_DEV_MODE": "", "ENV": "development"}):
            assert ChatIntegrationService._is_dev_mode() is True

    def test_get_dev_chat_plugin_returns_none_in_non_dev(self):
        from services.chat_integration_service import ChatIntegrationService

        with patch.object(ChatIntegrationService, "_is_dev_mode", return_value=False):
            result = ChatIntegrationService._get_dev_chat_plugin()
        assert result is None

    def test_get_dev_chat_plugin_returns_plugin_in_dev_mode(self):
        from plugins.chat.base_chat import BaseChatPlugin
        from services.chat_integration_service import ChatIntegrationService

        mock_plugin = MagicMock(spec=BaseChatPlugin)
        with patch.object(ChatIntegrationService, "_is_dev_mode", return_value=True):
            with patch("plugins.registry.PluginRegistry.get", return_value=mock_plugin):
                result = ChatIntegrationService._get_dev_chat_plugin()
        assert result is mock_plugin

    def test_get_dev_chat_plugin_returns_none_for_wrong_type(self):
        from services.chat_integration_service import ChatIntegrationService

        mock_plugin = MagicMock()  # Not a BaseChatPlugin
        with patch.object(ChatIntegrationService, "_is_dev_mode", return_value=True):
            with patch("plugins.registry.PluginRegistry.get", return_value=mock_plugin):
                result = ChatIntegrationService._get_dev_chat_plugin()
        assert result is None


class TestChatIntegrationServiceGetPlugin:
    def _make_db_ctx(self, rows=None):
        rows = rows or []
        repo = MagicMock()
        repo.list_connected.return_value = rows
        session = MagicMock()
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=session)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx, repo, session

    def test_get_chat_plugin_returns_none_when_no_rows(self):
        from services.chat_integration_service import ChatIntegrationService

        ctx, repo, session = self._make_db_ctx(rows=[])
        with patch("database.db.get_db_session", return_value=ctx):
            with patch("database.repositories.plugin_repo.PluginConfigRepository", return_value=repo):
                with patch.object(ChatIntegrationService, "_slack_env_plugin_fallback", return_value=False):
                    with patch.object(ChatIntegrationService, "_get_dev_chat_plugin", return_value=None):
                        result = ChatIntegrationService.get_chat_plugin(org_id=1)
        assert result is None

    def test_get_chat_plugin_returns_chat_plugin(self):
        from plugins.categories import PluginCategory
        from plugins.chat.base_chat import BaseChatPlugin
        from services.chat_integration_service import ChatIntegrationService

        mock_plugin = MagicMock(spec=BaseChatPlugin)
        row = MagicMock()
        row.category = PluginCategory.CHAT.value
        row.plugin_id = "slack"

        ctx, repo, session = self._make_db_ctx(rows=[row])

        with patch("database.db.get_db_session", return_value=ctx):
            with patch("database.repositories.plugin_repo.PluginConfigRepository", return_value=repo):
                with patch("plugins.registry.PluginRegistry.get", return_value=mock_plugin):
                    result = ChatIntegrationService.get_chat_plugin(org_id=1)
        assert result is mock_plugin

    def test_get_chat_integration_status_returns_configured(self):
        from plugins.categories import PluginCategory
        from plugins.chat.base_chat import BaseChatPlugin
        from services.chat_integration_service import ChatIntegrationService

        mock_plugin = MagicMock(spec=BaseChatPlugin)
        mock_plugin.display_name = "Slack"
        row = MagicMock()
        row.category = PluginCategory.CHAT.value
        row.plugin_id = "slack"
        row.integration_identifier = "team123"
        row.config = {"notification_channel": "#general"}
        row.connected_at = None

        ctx, repo, session = self._make_db_ctx(rows=[row])

        with patch("database.db.get_db_session", return_value=ctx):
            with patch("database.repositories.plugin_repo.PluginConfigRepository", return_value=repo):
                with patch("plugins.registry.PluginRegistry.get", return_value=mock_plugin):
                    result = ChatIntegrationService.get_chat_integration_status(org_id=1)
        assert result["configured"] is True
        assert result["source"] == "database"
        assert result["plugin_id"] == "slack"

    def test_get_chat_integration_status_returns_not_configured(self):
        from services.chat_integration_service import ChatIntegrationService

        ctx, repo, session = self._make_db_ctx(rows=[])
        with patch("database.db.get_db_session", return_value=ctx):
            with patch("database.repositories.plugin_repo.PluginConfigRepository", return_value=repo):
                with patch.object(ChatIntegrationService, "_get_dev_chat_plugin", return_value=None):
                    result = ChatIntegrationService.get_chat_integration_status(org_id=1)
        assert result["configured"] is False

    def test_get_chat_integration_status_uses_dev_fallback(self):
        from plugins.chat.base_chat import BaseChatPlugin
        from services.chat_integration_service import ChatIntegrationService

        mock_plugin = MagicMock(spec=BaseChatPlugin)
        mock_plugin.plugin_id = "slack"
        mock_plugin.display_name = "Slack Dev"

        ctx, repo, session = self._make_db_ctx(rows=[])
        with patch("database.db.get_db_session", return_value=ctx):
            with patch("database.repositories.plugin_repo.PluginConfigRepository", return_value=repo):
                with patch.object(ChatIntegrationService, "_get_dev_chat_plugin", return_value=mock_plugin):
                    result = ChatIntegrationService.get_chat_integration_status(org_id=1)
        assert result["configured"] is True
        assert result["source"] == "env_fallback"


# ---------------------------------------------------------------------------
# SAMLService.generate_authn_request
# ---------------------------------------------------------------------------


class TestSAMLServiceGenerateAuthnRequest:
    def test_generates_redirect_url(self):
        from services.sso_service import SAMLService

        config = {
            "idp_sso_url": "https://idp.example.com/sso/saml",
            "sp_entity_id": "https://my-sp/metadata",
        }
        url, state_id = SAMLService.generate_authn_request(
            org_id=1,
            config=config,
        )
        assert "SAMLRequest=" in url
        assert "idp.example.com" in url
        assert state_id is not None
        assert len(state_id) > 10

    def test_raises_when_no_idp_url(self):
        from services.sso_service import SAMLService

        with pytest.raises(ValueError, match="IdP SSO URL"):
            SAMLService.generate_authn_request(org_id=1, config={})

    def test_includes_relay_state_in_url(self):
        from services.sso_service import SAMLService

        config = {"idp_sso_url": "https://idp.example.com/sso"}
        url, state_id = SAMLService.generate_authn_request(
            org_id=1,
            config=config,
            relay_state="/dashboard",
        )
        assert "RelayState=" in url


# ---------------------------------------------------------------------------
# SSO state helpers
# ---------------------------------------------------------------------------


class TestSSOStateHelpers:
    def test_store_and_get_state(self):
        from services.sso_service import SSOState, get_sso_state, store_sso_state

        state = SSOState(org_id=42, provider="saml", nonce="nonce-abc")
        store_sso_state("test-key-123", state)
        retrieved = get_sso_state("test-key-123")
        assert retrieved is not None
        assert retrieved.org_id == 42

    def test_get_missing_state_returns_none(self):
        from services.sso_service import get_sso_state

        result = get_sso_state("nonexistent-key-xyz")
        assert result is None

    def test_get_state_removes_it(self):
        from services.sso_service import SSOState, get_sso_state, store_sso_state

        state = SSOState(org_id=99, provider="oidc", nonce="nonce-xyz")
        store_sso_state("pop-test-key", state)
        get_sso_state("pop-test-key")  # consume it
        result = get_sso_state("pop-test-key")  # should be gone
        assert result is None
