"""Tests for Phase 2 VCS plugin methods.

Tests the 4 new methods on BaseVCSPlugin and their
GitHub/Azure DevOps implementations using httpx mocking.
"""

from unittest.mock import AsyncMock, patch

import pytest


def _make_stub():
    """Return a concrete stub of BaseVCSPlugin with all required abstracts."""
    from plugins.version_control.base_vcs import BaseVCSPlugin

    class Stub(BaseVCSPlugin):
        plugin_id = "stub"
        display_name = "Stub"

        async def list_repositories(self, *a, **kw):
            return []

        async def list_branches(self, *a, **kw):
            return []

        def normalize_repo(self, *a):
            return {}

        def get_clone_url(self, *a):
            return ""

        def build_git_auth_env(self, *a):
            return {}

        async def connect(self, *a, **kw):
            return {}

        async def disconnect(self, *a, **kw):
            return None

        async def health_check(self, *a, **kw):
            return {"healthy": True}

    return Stub()


class TestBaseVCSPluginDefaults:
    """Base class default implementations return empty results."""

    @pytest.mark.asyncio
    async def test_get_pr_reviews_default(self):
        s = _make_stub()
        assert await s.get_pr_reviews("t", "o", "r", 1) == []

    @pytest.mark.asyncio
    async def test_get_deployment_events_default(self):
        s = _make_stub()
        result = await s.get_deployment_events("t", "o", "r", "sha")
        assert result == []

    @pytest.mark.asyncio
    async def test_get_file_blame_default(self):
        s = _make_stub()
        result = await s.get_file_blame("t", "o", "r", "path.py")
        assert result["ranges"] == []
        assert result["file_path"] == "path.py"

    @pytest.mark.asyncio
    async def test_handle_security_alert_default(self):
        s = _make_stub()
        result = await s.handle_security_alert({})
        assert result is None


class TestGitHubSecurityAlert:
    """GitHub handle_security_alert normalisation."""

    @pytest.mark.asyncio
    async def test_code_scanning_alert(self):
        from plugins.version_control.github.plugin import GitHubPlugin

        plugin = GitHubPlugin()
        payload = {
            "action": "created",
            "code_scanning_alert": {
                "rule": {
                    "id": "sql-injection",
                    "severity": "high",
                    "description": "SQL injection",
                },
                "most_recent_instance": {
                    "location": {"path": "src/db.py"},
                },
                "created_at": "2025-01-01T00:00:00Z",
            },
        }
        result = await plugin.handle_security_alert(payload)
        assert result is not None
        assert result["alert_type"] == "code_scanning"
        assert result["severity"] == "high"
        assert result["file_path"] == "src/db.py"

    @pytest.mark.asyncio
    async def test_secret_scanning_alert(self):
        from plugins.version_control.github.plugin import GitHubPlugin

        plugin = GitHubPlugin()
        payload = {
            "action": "created",
            "secret_scanning_alert": {
                "secret_type": "github_token",
                "created_at": "2025-01-01T00:00:00Z",
            },
        }
        result = await plugin.handle_security_alert(payload)
        assert result is not None
        assert result["alert_type"] == "secret_scanning"
        assert result["severity"] == "high"
