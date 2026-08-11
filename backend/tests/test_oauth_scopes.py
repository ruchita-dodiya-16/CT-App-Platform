"""Tests for OAuth provider scopes.

GitHub login uses identity-only scopes (read:user user:email).
Integration/repo/org permissions are handled by the GitHub App.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import patch


class TestGitHubScopes:
    @patch.dict(os.environ, {"GH_CLIENT_ID": "test_id", "GH_CLIENT_SECRET": "test_secret"})
    def test_github_has_identity_scopes(self):
        """GitHub login must use identity-only scopes after migration."""
        from core.config import get_settings

        get_settings.cache_clear()
        from services.oauth_providers import GitHubProvider

        p = GitHubProvider()
        scopes = set(p.scopes.replace(",", " ").split())
        # Must have identity scopes
        assert "read:user" in scopes
        assert "user:email" in scopes

    @patch.dict(os.environ, {"GH_CLIENT_ID": "test_id", "GH_CLIENT_SECRET": "test_secret"})
    def test_github_does_not_have_integration_scopes(self):
        """Login must NOT request repo/org/webhook scopes (GitHub App handles those)."""
        from core.config import get_settings

        get_settings.cache_clear()
        from services.oauth_providers import GitHubProvider

        p = GitHubProvider()
        scopes = set(p.scopes.replace(",", " ").split())
        assert "repo" not in scopes, "Login must not request 'repo' scope — use GitHub App for integration"
        assert "admin:repo_hook" not in scopes
        assert "workflow" not in scopes
        assert "admin:org" not in scopes
        assert "read:org" not in scopes

    @patch.dict(os.environ, {"GH_CLIENT_ID": "test_id", "GH_CLIENT_SECRET": "test_secret"})
    def test_github_has_link_mode(self):
        from core.config import get_settings

        get_settings.cache_clear()
        from services.oauth_providers import GitHubProvider, OAuthCapability

        p = GitHubProvider()
        assert OAuthCapability.LINK_MODE in p.capabilities
