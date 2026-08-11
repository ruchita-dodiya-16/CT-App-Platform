"""Extended VCS integration service tests.

Covers VCSIntegrationService methods that return early when no plugin is
configured or no token is available. Mocks the plugin registry.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.vcs_integration_service import VCSIntegrationService


def _make_vcs_plugin(valid_token="tok123"):
    """Build a minimal fake VCS plugin."""
    p = MagicMock()
    p.display_name = "GitHub"
    p.get_clone_url = MagicMock(return_value="https://github.com/org/repo.git")
    p.build_git_auth_env = MagicMock(return_value={"GIT_TOKEN": valid_token})
    p.list_repositories = AsyncMock(return_value=[{"full_name": "org/repo"}])
    p.list_branches = AsyncMock(return_value=[{"name": "main"}])
    p.list_pull_requests = AsyncMock(return_value=[{"number": 1}])
    p.create_pr_review = AsyncMock(return_value={"ok": True, "id": 99})
    p.verify_token = AsyncMock(return_value={"ok": True, "user": "alice"})
    p.ensure_credential_valid = AsyncMock(return_value=MagicMock(valid=True, access_token=valid_token))
    return p


# ---------------------------------------------------------------------------
# get_vcs_plugin_by_id
# ---------------------------------------------------------------------------


class TestGetVcsPluginById:
    def test_returns_none_when_not_found(self):
        with patch("plugins.registry.PluginRegistry.get", return_value=None):
            result = VCSIntegrationService.get_vcs_plugin_by_id("nonexistent")
        assert result is None

    def test_returns_none_when_not_vcs_plugin(self):
        not_vcs = MagicMock(spec=[])  # no BaseVCSPlugin subclass
        with patch("plugins.registry.PluginRegistry.get", return_value=not_vcs):
            result = VCSIntegrationService.get_vcs_plugin_by_id("slack")
        assert result is None


# ---------------------------------------------------------------------------
# get_vcs_status
# ---------------------------------------------------------------------------


class TestGetVcsStatus:
    def test_returns_not_configured_when_no_rows(self):
        mock_repo = MagicMock()
        mock_repo.list_connected.return_value = []

        mock_session = MagicMock()
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_session)
        ctx.__exit__ = MagicMock(return_value=False)

        with (
            patch("database.db.get_db_session", return_value=ctx),
            patch("database.repositories.plugin_repo.PluginConfigRepository", return_value=mock_repo),
        ):
            result = VCSIntegrationService.get_vcs_status(org_id=1)

        assert result["configured"] is False

    def test_returns_configured_when_vcs_row_found(self):
        from plugins.categories import PluginCategory
        from plugins.version_control.base_vcs import BaseVCSPlugin

        row = MagicMock()
        row.category = PluginCategory.VERSION_CONTROL.value
        row.plugin_id = "github"
        row.integration_identifier = "org/app"
        row.credential_status = "valid"
        row.connected_at = None

        mock_repo = MagicMock()
        mock_repo.list_connected.return_value = [row]

        # Plugin must be an instance of BaseVCSPlugin to pass isinstance check
        plugin = MagicMock(spec=BaseVCSPlugin)
        plugin.display_name = "GitHub"

        mock_session = MagicMock()
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_session)
        ctx.__exit__ = MagicMock(return_value=False)

        with (
            patch("database.db.get_db_session", return_value=ctx),
            patch("database.repositories.plugin_repo.PluginConfigRepository", return_value=mock_repo),
            patch("plugins.registry.PluginRegistry.get", return_value=plugin),
        ):
            result = VCSIntegrationService.get_vcs_status(org_id=1)

        assert result["configured"] is True
        assert result["plugin_id"] == "github"


# ---------------------------------------------------------------------------
# list_repositories
# ---------------------------------------------------------------------------


class TestListRepositories:
    @pytest.mark.asyncio
    async def test_returns_empty_when_no_plugin(self):
        with patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=None):
            result = await VCSIntegrationService.list_repositories(org_id=1)
        assert result == []

    @pytest.mark.asyncio
    async def test_returns_empty_when_no_token(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value=None),
        ):
            result = await VCSIntegrationService.list_repositories(org_id=1)
        assert result == []

    @pytest.mark.asyncio
    async def test_returns_repos_from_plugin(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value="tok"),
        ):
            result = await VCSIntegrationService.list_repositories(org_id=1)
        assert len(result) == 1
        assert result[0]["full_name"] == "org/repo"


# ---------------------------------------------------------------------------
# list_branches
# ---------------------------------------------------------------------------


class TestListBranches:
    @pytest.mark.asyncio
    async def test_returns_empty_when_no_plugin(self):
        with patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=None):
            result = await VCSIntegrationService.list_branches(org_id=1, repository={})
        assert result == []

    @pytest.mark.asyncio
    async def test_returns_empty_when_no_token(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value=None),
        ):
            result = await VCSIntegrationService.list_branches(org_id=1, repository={})
        assert result == []

    @pytest.mark.asyncio
    async def test_returns_branches_from_plugin(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value="tok"),
        ):
            result = await VCSIntegrationService.list_branches(org_id=1, repository={"name": "repo"})
        assert len(result) == 1


# ---------------------------------------------------------------------------
# get_clone_url
# ---------------------------------------------------------------------------


class TestGetCloneUrl:
    def test_returns_empty_when_no_plugin(self):
        with patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=None):
            result = VCSIntegrationService.get_clone_url(org_id=1, repo={})
        assert result == ""

    def test_delegates_to_plugin(self):
        plugin = _make_vcs_plugin()
        with patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin):
            result = VCSIntegrationService.get_clone_url(org_id=1, repo={"name": "repo"})
        assert "github.com" in result


# ---------------------------------------------------------------------------
# build_git_auth_env
# ---------------------------------------------------------------------------


class TestBuildGitAuthEnv:
    @pytest.mark.asyncio
    async def test_returns_empty_when_no_plugin(self):
        with patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=None):
            result = await VCSIntegrationService.build_git_auth_env(org_id=1)
        assert result == {}

    @pytest.mark.asyncio
    async def test_returns_env_from_plugin(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value="tok"),
        ):
            result = await VCSIntegrationService.build_git_auth_env(org_id=1)
        assert "GIT_TOKEN" in result


# ---------------------------------------------------------------------------
# verify_token
# ---------------------------------------------------------------------------


class TestVerifyToken:
    @pytest.mark.asyncio
    async def test_returns_error_when_no_plugin(self):
        with patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=None):
            result = await VCSIntegrationService.verify_token(org_id=1)
        assert result["ok"] is False
        assert "No version control" in result["error"]

    @pytest.mark.asyncio
    async def test_returns_error_when_no_token(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value=None),
        ):
            result = await VCSIntegrationService.verify_token(org_id=1)
        assert result["ok"] is False

    @pytest.mark.asyncio
    async def test_delegates_to_plugin(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value="tok"),
        ):
            result = await VCSIntegrationService.verify_token(org_id=1)
        assert result["ok"] is True


# ---------------------------------------------------------------------------
# list_pull_requests
# ---------------------------------------------------------------------------


class TestListPullRequests:
    @pytest.mark.asyncio
    async def test_returns_empty_when_no_plugin(self):
        with patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=None):
            result = await VCSIntegrationService.list_pull_requests(1, "org", "repo")
        assert result == []

    @pytest.mark.asyncio
    async def test_returns_empty_when_no_token(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value=None),
        ):
            result = await VCSIntegrationService.list_pull_requests(1, "org", "repo")
        assert result == []

    @pytest.mark.asyncio
    async def test_delegates_to_plugin(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value="tok"),
        ):
            result = await VCSIntegrationService.list_pull_requests(1, "org", "repo")
        assert len(result) == 1


# ---------------------------------------------------------------------------
# create_pr_review
# ---------------------------------------------------------------------------


class TestCreatePrReview:
    @pytest.mark.asyncio
    async def test_returns_error_when_no_plugin(self):
        with patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=None):
            result = await VCSIntegrationService.create_pr_review(1, "org", "repo", 1, "body", "APPROVE")
        assert result["ok"] is False

    @pytest.mark.asyncio
    async def test_returns_error_when_no_token(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value=None),
        ):
            result = await VCSIntegrationService.create_pr_review(1, "org", "repo", 1, "body", "APPROVE")
        assert result["ok"] is False

    @pytest.mark.asyncio
    async def test_delegates_to_plugin(self):
        plugin = _make_vcs_plugin()
        with (
            patch.object(VCSIntegrationService, "get_vcs_plugin", return_value=plugin),
            patch.object(VCSIntegrationService, "get_valid_token", return_value="tok"),
        ):
            result = await VCSIntegrationService.create_pr_review(1, "org", "repo", 1, "body", "APPROVE")
        assert result["ok"] is True
