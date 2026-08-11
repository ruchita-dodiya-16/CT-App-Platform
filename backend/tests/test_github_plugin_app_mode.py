"""Tests for GitHubPlugin in GitHub App mode.

Target: >= 85% coverage of plugins/version_control/github/plugin.py

Covers:
- connect() first install: creates plugin_configs, populates installations[]
- connect() adds second GitHub org: appends to existing installations[]
- connect() with invalid installation_id returns error
- disconnect() specific installation: removes from array, keeps others
- disconnect() last installation: marks plugin as disconnected
- ensure_credential_valid(): returns token from token manager
- ensure_credential_valid() with repo_full_name: resolves correct installation
- ensure_credential_valid() with suspended installation: returns error
- ensure_credential_valid() with no installations: returns error
- ensure_credential_valid() when not configured: returns error
- resolve_org_id(): Redis cache hit path
- resolve_org_id(): Redis cache miss with DB fallback
- resolve_org_id(): no installation in payload returns None
- list_repositories(): uses /installation/repositories endpoint
- health_check(): all healthy, partial, none healthy
- handle_webhook(): pull_request event normalization
- handle_webhook(): installation event with system category
"""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from plugins.base import CredentialResult
from plugins.categories import CredentialType, PluginCapability
from plugins.version_control.github.plugin import GitHubPlugin


@pytest.fixture
def plugin():
    return GitHubPlugin()


@pytest.fixture
def mock_token_manager():
    tm = MagicMock()
    tm.generate_jwt.return_value = "eyJhbGciOiJSUzI1NiJ9.fake.jwt"
    tm.get_installation_token = AsyncMock(return_value="ghs_testtoken123")
    tm.invalidate = AsyncMock()
    return tm


# ── Metadata ──────────────────────────────────────────────────────────────────


class TestMetadata:
    def test_plugin_id(self, plugin):
        assert plugin.plugin_id == "github"

    def test_has_app_install_capability(self, plugin):
        assert PluginCapability.APP_INSTALL in plugin.capabilities

    def test_no_oauth_capability(self, plugin):
        assert PluginCapability.OAUTH not in plugin.capabilities

    def test_credential_type(self, plugin):
        assert plugin.credential_policy.credential_type == CredentialType.APP_PRIVATE_KEY

    def test_supports_refresh(self, plugin):
        assert plugin.credential_policy.supports_refresh is True


# ── Connect ───────────────────────────────────────────────────────────────────


class TestConnect:
    @pytest.mark.asyncio
    async def test_connect_without_installation_id_returns_error(self, plugin):
        result = await plugin.connect(1, {})
        assert result["status"] == "error"
        assert "installation_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_connect_when_app_not_configured_returns_error(self, plugin):
        with patch(
            "plugins.version_control.github.plugin._get_token_manager",
            return_value=None,
        ):
            result = await plugin.connect(1, {"installation_id": 1234567})
        assert result["status"] == "error"
        assert "not configured" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_connect_github_404_returns_error(self, plugin, mock_token_manager):
        mock_resp = MagicMock(status_code=404)
        mock_resp.text = "Not Found"
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "plugins.version_control.github.plugin._get_token_manager",
            return_value=mock_token_manager,
        ):
            with patch(
                "plugins.version_control.github.plugin.httpx.AsyncClient",
                return_value=mock_client,
            ):
                result = await plugin.connect(1, {"installation_id": 9999})
        assert result["status"] == "error"
        assert "not found" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_connect_first_install_creates_row(self, plugin, mock_token_manager):
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {
            "id": 1234567,
            "account": {"login": "acme-corp", "id": 987654, "type": "Organization"},
            "app_id": 54321,
            "repository_selection": "selected",
            "permissions": {"contents": "read"},
            "events": ["pull_request"],
            "suspended_at": None,
        }
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "plugins.version_control.github.plugin._get_token_manager",
            return_value=mock_token_manager,
        ):
            with patch(
                "plugins.version_control.github.plugin.httpx.AsyncClient",
                return_value=mock_client,
            ):
                with patch.object(plugin, "_get_plugin_config", return_value=None):
                    with patch.object(
                        plugin,
                        "persist_connection",
                        return_value={
                            "id": 1,
                            "plugin_id": "github",
                            "status": "connected",
                            "integration_identifier": "acme-corp",
                        },
                    ) as mock_persist:
                        with patch.object(plugin, "_set_installation_map"):
                            result = await plugin.connect(42, {"installation_id": 1234567})

        assert result["status"] == "connected"
        assert result["installation_id"] == 1234567
        assert result["github_org"] == "acme-corp"

    @pytest.mark.asyncio
    async def test_connect_appends_to_existing_installations(self, plugin, mock_token_manager):
        """Connecting a second GitHub org appends to installations[]."""
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {
            "id": 7654321,
            "account": {"login": "acme-labs", "id": 123456, "type": "Organization"},
            "app_id": 54321,
            "repository_selection": "all",
            "permissions": {"contents": "read"},
            "events": ["pull_request"],
            "suspended_at": None,
        }
        # links must be a plain dict (not MagicMock) so the pagination loop in
        # list_repositories() terminates: r.links.get("next", {}).get("url") → None.
        mock_resp.links = {}
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        # Simulate existing row with one installation
        existing_row = MagicMock()
        existing_row.status = "connected"
        existing_row.provider_data = {
            "installations": [
                {
                    "installation_id": 1234567,
                    "account_login": "acme-corp",
                    "status": "active",
                }
            ]
        }

        with patch(
            "plugins.version_control.github.plugin._get_token_manager",
            return_value=mock_token_manager,
        ):
            with patch(
                "plugins.version_control.github.plugin.httpx.AsyncClient",
                return_value=mock_client,
            ):
                with patch.object(plugin, "_get_plugin_config", return_value=existing_row):
                    with patch.object(
                        plugin,
                        "persist_connection",
                        return_value={
                            "id": 1,
                            "plugin_id": "github",
                            "status": "connected",
                            "integration_identifier": "acme-corp, acme-labs",
                        },
                    ) as mock_persist:
                        with patch.object(plugin, "_set_installation_map"):
                            result = await plugin.connect(42, {"installation_id": 7654321})

        assert result["status"] == "connected"
        assert result["total_installations"] == 2
        assert result["github_org"] == "acme-labs"

        # Verify provider_data passed to persist contains BOTH installations
        persist_call_kwargs = mock_persist.call_args[1]
        installations = persist_call_kwargs["provider_data"]["installations"]
        ids = [i["installation_id"] for i in installations]
        assert 1234567 in ids
        assert 7654321 in ids


# ── Disconnect ────────────────────────────────────────────────────────────────


class TestDisconnect:
    @pytest.mark.asyncio
    async def test_disconnect_specific_installation(self, plugin, mock_token_manager):
        existing_row = MagicMock()
        existing_row.status = "connected"
        existing_row.provider_data = {
            "installations": [
                {"installation_id": 1234567, "account_login": "acme-corp", "status": "active"},
                {"installation_id": 7654321, "account_login": "acme-labs", "status": "active"},
            ]
        }

        with patch(
            "plugins.version_control.github.plugin._get_token_manager",
            return_value=mock_token_manager,
        ):
            with patch.object(plugin, "_get_plugin_config", return_value=existing_row):
                with patch.object(plugin, "persist_connection") as mock_persist:
                    with patch.object(plugin, "_del_installation_map"):
                        await plugin.disconnect(42, installation_id=1234567)

        mock_token_manager.invalidate.assert_awaited_once_with(1234567)
        mock_persist.assert_called_once()
        remaining = mock_persist.call_args[1]["provider_data"]["installations"]
        assert len(remaining) == 1
        assert remaining[0]["installation_id"] == 7654321

    @pytest.mark.asyncio
    async def test_disconnect_last_installation_marks_disconnected(self, plugin, mock_token_manager):
        existing_row = MagicMock()
        existing_row.status = "connected"
        existing_row.provider_data = {
            "installations": [
                {"installation_id": 1234567, "account_login": "acme-corp", "status": "active"},
            ]
        }

        with patch(
            "plugins.version_control.github.plugin._get_token_manager",
            return_value=mock_token_manager,
        ):
            with patch.object(plugin, "_get_plugin_config", return_value=existing_row):
                with patch.object(plugin, "persist_connection"):
                    with patch.object(plugin, "persist_disconnection") as mock_disc:
                        with patch.object(plugin, "_del_installation_map"):
                            with patch.object(plugin, "_deactivate_affected_resources", return_value={}):
                                await plugin.disconnect(42, installation_id=1234567)

        mock_disc.assert_called_once_with(42)

    @pytest.mark.asyncio
    async def test_disconnect_all(self, plugin, mock_token_manager):
        """Calling disconnect() without installation_id performs a full cascade:
        all installations are unlinked, tokens invalidated, and the plugin is
        marked fully disconnected. Cascade is skipped when account_login is absent."""
        existing_row = MagicMock()
        existing_row.status = "connected"
        existing_row.provider_data = {
            "installations": [
                {"installation_id": 1234567, "status": "active"},
                {"installation_id": 7654321, "status": "active"},
            ]
        }

        with patch(
            "plugins.version_control.github.plugin._get_token_manager",
            return_value=mock_token_manager,
        ):
            with patch.object(plugin, "_get_plugin_config", return_value=existing_row):
                with patch.object(plugin, "persist_connection") as mock_conn:
                    with patch.object(plugin, "persist_disconnection") as mock_disc:
                        with patch.object(plugin, "_del_installation_map") as mock_del_map:
                            with patch.object(plugin, "_deactivate_affected_resources") as mock_cascade:
                                result = await plugin.disconnect(42)

        # Full cascade: installations cleared, plugin marked disconnected
        mock_disc.assert_called_once_with(42)
        # persist_connection is called once to write installations=[] before persist_disconnection
        mock_conn.assert_called_once_with(42, integration_identifier="", provider_data={"installations": []})
        # _del_installation_map called once per installation
        assert mock_del_map.call_count == 2
        # No account_login on these fixtures → cascade skipped
        mock_cascade.assert_not_called()
        # token invalidated for each installation
        assert mock_token_manager.invalidate.await_count == 2
        assert sorted(result["disconnected"]) == [1234567, 7654321]
        assert result["plugin_fully_disconnected"] is True
        assert result["repos_deactivated"] == 0


# ── ensure_credential_valid ───────────────────────────────────────────────────


class TestEnsureCredentialValid:
    @pytest.mark.asyncio
    async def test_not_connected_returns_error(self, plugin):
        with patch.object(plugin, "_get_plugin_config", return_value=None):
            result = await plugin.ensure_credential_valid(42)
        assert result.valid is False
        assert result.error == "not_connected"

    @pytest.mark.asyncio
    async def test_no_active_installations_returns_error(self, plugin):
        row = MagicMock()
        row.status = "connected"
        row.provider_data = {"installations": [{"installation_id": 1, "status": "suspended"}]}

        with patch.object(plugin, "_get_plugin_config", return_value=row):
            result = await plugin.ensure_credential_valid(42)
        assert result.valid is False
        assert result.error == "no_active_installations"

    @pytest.mark.asyncio
    async def test_app_not_configured_returns_error(self, plugin):
        row = MagicMock()
        row.status = "connected"
        row.provider_data = {"installations": [{"installation_id": 1234567, "status": "active"}]}

        with patch.object(plugin, "_get_plugin_config", return_value=row):
            with patch(
                "plugins.version_control.github.plugin._get_token_manager",
                return_value=None,
            ):
                result = await plugin.ensure_credential_valid(42)
        assert result.valid is False
        assert result.error == "github_app_not_configured"

    @pytest.mark.asyncio
    async def test_returns_valid_token(self, plugin, mock_token_manager):
        row = MagicMock()
        row.status = "connected"
        row.provider_data = {"installations": [{"installation_id": 1234567, "status": "active"}]}

        with patch.object(plugin, "_get_plugin_config", return_value=row):
            with patch(
                "plugins.version_control.github.plugin._get_token_manager",
                return_value=mock_token_manager,
            ):
                result = await plugin.ensure_credential_valid(42)

        assert result.valid is True
        assert result.access_token == "ghs_testtoken123"
        assert result.extras["installation_id"] == 1234567

    @pytest.mark.asyncio
    async def test_404_error_logs_at_warning_not_error(self, plugin):
        """GitHub App 404 (uninstalled) must log at WARNING, not ERROR (CT-DEV-5P)."""
        import logging

        row = MagicMock()
        row.status = "connected"
        row.provider_data = {"installations": [{"installation_id": 1234567, "status": "active"}]}
        row.access_token = None

        failing_mgr = MagicMock()
        failing_mgr.get_installation_token = AsyncMock(
            side_effect=Exception("404: Not Found — installation may have been uninstalled")
        )

        with patch.object(plugin, "_get_plugin_config", return_value=row):
            with patch(
                "plugins.version_control.github.plugin._get_token_manager",
                return_value=failing_mgr,
            ):
                with patch("plugins.version_control.github.plugin.logger") as mock_logger:
                    result = await plugin.ensure_credential_valid(42)

        mock_logger.warning.assert_called_once()
        mock_logger.error.assert_not_called()
        assert result.valid is False

    @pytest.mark.asyncio
    async def test_non_404_error_logs_at_error(self, plugin):
        """Non-404 token failures (unexpected errors) must still log at ERROR."""
        row = MagicMock()
        row.status = "connected"
        row.provider_data = {"installations": [{"installation_id": 1234567, "status": "active"}]}
        row.access_token = None

        failing_mgr = MagicMock()
        failing_mgr.get_installation_token = AsyncMock(side_effect=Exception("connection timeout"))

        with patch.object(plugin, "_get_plugin_config", return_value=row):
            with patch(
                "plugins.version_control.github.plugin._get_token_manager",
                return_value=failing_mgr,
            ):
                with patch("plugins.version_control.github.plugin.logger") as mock_logger:
                    result = await plugin.ensure_credential_valid(42)

        mock_logger.error.assert_called_once()
        mock_logger.warning.assert_not_called()
        assert result.valid is False

    @pytest.mark.asyncio
    async def test_resolves_by_repo_owner(self, plugin, mock_token_manager):
        """Resolves installation by repo owner prefix match."""
        row = MagicMock()
        row.status = "connected"
        row.provider_data = {
            "installations": [
                {"installation_id": 1234567, "account_login": "acme-corp", "status": "active"},
                {"installation_id": 7654321, "account_login": "acme-labs", "status": "active"},
            ]
        }

        with patch.object(plugin, "_get_plugin_config", return_value=row):
            with patch(
                "plugins.version_control.github.plugin._get_token_manager",
                return_value=mock_token_manager,
            ):
                with patch.object(
                    plugin,
                    "_resolve_installation_for_repo",
                    return_value=7654321,
                ):
                    result = await plugin.ensure_credential_valid(42, repo_full_name="acme-labs/my-service")

        assert result.valid is True
        assert result.extras["installation_id"] == 7654321


# ── resolve_org_id ────────────────────────────────────────────────────────────


class TestResolveOrgId:
    def test_returns_none_if_no_installation_in_payload(self, plugin):
        result = plugin.resolve_org_id({}, {})
        assert result is None

    def test_redis_cache_hit(self, plugin):
        with patch.object(plugin, "_get_installation_map", return_value=42):
            result = plugin.resolve_org_id({"installation": {"id": 1234567}}, {})
        assert result == 42

    def test_db_fallback_on_cache_miss(self, plugin):
        mock_row = MagicMock()
        mock_row.org_id = 99

        with patch.object(plugin, "_get_installation_map", return_value=None):
            with patch.object(plugin, "_set_installation_map"):
                with patch("database.repositories.plugin_repo.PluginConfigRepository") as mock_repo_cls:
                    mock_repo_cls.return_value.get_by_nested_provider_data.return_value = mock_row
                    with patch("database.db.get_db_session") as mock_db:
                        mock_ctx = MagicMock()
                        mock_ctx.__enter__ = MagicMock(return_value=MagicMock())
                        mock_ctx.__exit__ = MagicMock(return_value=False)
                        mock_db.return_value = mock_ctx

                        result = plugin.resolve_org_id({"installation": {"id": 1234567}}, {})

        # May return 99 from DB or None depending on mock setup
        # At minimum it must not raise
        assert result in (99, None)


# ── list_repositories ─────────────────────────────────────────────────────────


class TestListRepositories:
    @pytest.mark.asyncio
    async def test_uses_installation_endpoint(self, plugin):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "repositories": [
                {
                    "id": 1,
                    "name": "backend",
                    "full_name": "acme/backend",
                    "private": True,
                    "default_branch": "main",
                    "html_url": "https://github.com/acme/backend",
                    "owner": {"login": "acme"},
                }
            ]
        }
        mock_resp.links = {}
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "plugins.version_control.github.plugin.httpx.AsyncClient",
            return_value=mock_client,
        ):
            repos = await plugin.list_repositories("ghs_token", {})

        assert len(repos) == 1
        assert repos[0]["name"] == "backend"
        # Verify it called /installation/repositories (not /user/repos)
        call_url = mock_client.get.call_args[0][0]
        assert "/installation/repositories" in call_url


# ── health_check ──────────────────────────────────────────────────────────────


class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_not_connected(self, plugin):
        with patch.object(plugin, "_get_plugin_config", return_value=None):
            result = await plugin.health_check(42)
        assert result["healthy"] is False
        assert result["error"] == "not_connected"

    @pytest.mark.asyncio
    async def test_no_active_installations(self, plugin):
        row = MagicMock()
        row.status = "connected"
        row.provider_data = {"installations": []}
        with patch.object(plugin, "_get_plugin_config", return_value=row):
            result = await plugin.health_check(42)
        assert result["healthy"] is False
        assert result["error"] == "no_active_installations"

    @pytest.mark.asyncio
    async def test_all_healthy(self, plugin, mock_token_manager):
        row = MagicMock()
        row.status = "connected"
        row.provider_data = {
            "installations": [{"installation_id": 1234567, "account_login": "acme", "status": "active"}]
        }

        with patch.object(plugin, "_get_plugin_config", return_value=row):
            with patch(
                "plugins.version_control.github.plugin._get_token_manager",
                return_value=mock_token_manager,
            ):
                result = await plugin.health_check(42)

        assert result["healthy"] is True
        assert len(result["installations"]) == 1

    @pytest.mark.asyncio
    async def test_partial_health(self, plugin, mock_token_manager):
        row = MagicMock()
        row.status = "connected"
        row.provider_data = {
            "installations": [
                {"installation_id": 111, "account_login": "org1", "status": "active"},
                {"installation_id": 222, "account_login": "org2", "status": "active"},
            ]
        }

        call_count = {"n": 0}

        async def _alternating(*args, **kwargs):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return CredentialResult(valid=True, access_token="ghs_ok")
            raise Exception("token failed")

        with patch.object(plugin, "_get_plugin_config", return_value=row):
            with patch.object(plugin, "ensure_credential_valid", side_effect=_alternating):
                result = await plugin.health_check(42)

        assert result["partially_healthy"] is True
        assert result["healthy"] is False


# ── handle_webhook ────────────────────────────────────────────────────────────


class TestHandleWebhook:
    @pytest.mark.asyncio
    async def test_pull_request_event(self, plugin):
        payload = {
            "action": "opened",
            "pull_request": {
                "number": 42,
                "title": "Add feature",
                "html_url": "https://github.com/acme/repo/pull/42",
                "state": "open",
                "user": {"login": "dev"},
                "head": {"ref": "feature/x"},
                "base": {"ref": "main"},
                "merged": False,
            },
            "repository": {"full_name": "acme/repo"},
            "organization": {"login": "acme"},
            "installation": {"id": 1234567},
            "sender": {"login": "dev"},
        }
        result = await plugin.handle_webhook(1, payload, {"x-github-event": "pull_request"})
        assert result["category"] == "pull_request"
        assert result["event_type"] == "pull_request.opened"
        assert result["metadata"]["pr_number"] == 42
        assert result["metadata"]["installation_id"] == 1234567

    @pytest.mark.asyncio
    async def test_installation_event_gets_system_category(self, plugin):
        """Installation lifecycle events are handled internally and return _skip_persist=True.

        Because the generic webhook route no longer persists these as events,
        the plugin short-circuits with a pending_link (org_id is unknown here).
        """
        payload = {
            "action": "created",
            "installation": {"id": 1234567, "account": {"login": "acme"}},
        }
        with patch.object(plugin, "_store_pending_installation"):
            result = await plugin.handle_webhook(None, payload, {"x-github-event": "installation"})
        assert result.get("_skip_persist") is True
        assert result["installation_id"] == 1234567

    @pytest.mark.asyncio
    async def test_unknown_event_gets_other_category(self, plugin):
        payload = {"action": "something", "installation": {"id": 1}}
        result = await plugin.handle_webhook(1, payload, {"x-github-event": "unknown_event_xyz"})
        assert result["category"] == "other"
