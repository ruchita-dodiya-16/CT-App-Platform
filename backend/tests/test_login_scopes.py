"""Verify that GitHub OAuth login scopes are identity-only.

These tests guard against accidental scope expansion. The GitHub OAuth
App is for platform USER LOGIN only. Repo/org/webhook access must NOT
be requested during login — that is the GitHub App's job.

Target: 100% coverage (simple but high-security-impact guard rail).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from services.oauth_providers import GitHubProvider

ALLOWED_SCOPES = {"read:user", "user:email"}
FORBIDDEN_SCOPES = {
    "repo",
    "admin:org_hook",
    "admin:repo_hook",
    "workflow",
    "admin:org",
    "read:org",
    "write:org",
    "delete:repo",
    "public_repo",
}


class TestGitHubLoginScopes:
    """Guard rail: login OAuth scopes must be identity-only."""

    def setup_method(self):
        self.provider = GitHubProvider()

    def test_scopes_are_string(self):
        assert isinstance(self.provider.scopes, str)

    def test_allowed_scopes_present(self):
        scope_set = set(self.provider.scopes.replace(",", " ").split())
        for scope in ALLOWED_SCOPES:
            assert scope in scope_set, (
                f"Expected scope '{scope}' to be in GitHub login scopes. Current scopes: {self.provider.scopes!r}"
            )

    def test_no_forbidden_scopes(self):
        scope_set = set(self.provider.scopes.replace(",", " ").split())
        for scope in FORBIDDEN_SCOPES:
            assert scope not in scope_set, (
                f"Forbidden scope '{scope}' found in GitHub login scopes! "
                f"Login must use identity-only scopes. "
                f"Current scopes: {self.provider.scopes!r}. "
                f"Integration permissions belong in the GitHub App, not here."
            )

    def test_scopes_are_exactly_identity_only(self):
        """Exact guard: any change to login scopes must be intentional."""
        scope_set = set(self.provider.scopes.replace(",", " ").split())
        assert scope_set == ALLOWED_SCOPES, (
            f"GitHub login scopes changed from expected {ALLOWED_SCOPES}. "
            f"Got: {scope_set}. "
            f"If you intentionally changed this, update this test AND the "
            f"architecture docs explaining why broader scopes are needed for login."
        )

    def test_authorize_url_contains_only_identity_scopes(self):
        """Verify the URL built for login does not carry integration scopes."""
        url = self.provider.get_authorize_url(
            redirect_uri="http://localhost:8000/callback",
            state="test-state",
        )
        assert "scope=read%3Auser+user%3Aemail" in url or "scope=read:user" in url
        assert "repo" not in url or "read:user" in url  # 'repo' must not appear standalone
        assert "admin%3Aorg" not in url
        assert "admin:org" not in url
        assert "admin%3Arepo_hook" not in url
        assert "workflow" not in url


class TestGitHubPluginNoOAuth:
    """Guard rail: GitHubPlugin must NOT have OAuth methods after migration."""

    def test_no_get_authorize_url(self):
        from plugins.version_control.github.plugin import GitHubPlugin

        plugin = GitHubPlugin()
        assert not hasattr(plugin, "get_authorize_url"), (
            "GitHubPlugin.get_authorize_url was found. "
            "OAuth methods should have been removed. "
            "GitHub integration uses App install, not OAuth."
        )

    def test_no_exchange_code(self):
        from plugins.version_control.github.plugin import GitHubPlugin

        plugin = GitHubPlugin()
        assert not hasattr(plugin, "exchange_code"), (
            "GitHubPlugin.exchange_code was found. OAuth methods should have been removed."
        )

    def test_no_full_scopes_constant(self):
        from plugins.version_control.github.plugin import GitHubPlugin

        plugin = GitHubPlugin()
        assert not hasattr(plugin, "FULL_SCOPES"), (
            "GitHubPlugin.FULL_SCOPES was found. This OAuth scope constant should have been removed."
        )

    def test_has_app_install_capability(self):
        from plugins.categories import PluginCapability
        from plugins.version_control.github.plugin import GitHubPlugin

        plugin = GitHubPlugin()
        assert PluginCapability.APP_INSTALL in plugin.capabilities, (
            "GitHubPlugin should declare APP_INSTALL capability."
        )

    def test_credential_type_is_app_key(self):
        from plugins.categories import CredentialType
        from plugins.version_control.github.plugin import GitHubPlugin

        plugin = GitHubPlugin()
        assert plugin.credential_policy.credential_type == CredentialType.APP_PRIVATE_KEY, (
            "GitHubPlugin should use APP_PRIVATE_KEY credential type, not OAUTH."
        )
