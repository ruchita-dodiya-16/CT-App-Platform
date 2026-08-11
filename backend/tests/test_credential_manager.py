"""Tests for credential lifecycle manager."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from plugins.base import CredentialPolicy, CredentialResult
from plugins.categories import CredentialType
from services.credential_manager import CredentialManager


def _make_plugin(
    supports_refresh=True,
    ttl=3600,
    validate_interval=600,
    cred_type=CredentialType.OAUTH,
):
    plugin = MagicMock()
    plugin.plugin_id = "test_plugin"
    plugin.credential_policy = CredentialPolicy(
        credential_type=cred_type,
        supports_refresh=supports_refresh,
        ttl_seconds=ttl,
        refresh_threshold_pct=0.15,
        validate_interval=validate_interval,
    )
    plugin.validate_credential = AsyncMock(return_value=True)
    plugin.refresh_credential = AsyncMock(return_value={"access_token": "new_token"})
    plugin.on_credential_expired = AsyncMock()
    return plugin


class TestEnsureValid:
    @pytest.mark.asyncio
    async def test_no_credential(self):
        plugin = _make_plugin()
        result = await CredentialManager.ensure_valid(plugin, 1, None)
        assert not result.valid
        assert "No credential" in result.error

    @pytest.mark.asyncio
    async def test_expired_with_refresh(self):
        plugin = _make_plugin(supports_refresh=True)
        stored = {"access_token": "old"}
        expired = datetime.now(timezone.utc) - timedelta(hours=1)
        result = await CredentialManager.ensure_valid(
            plugin,
            1,
            stored,
            expires_at=expired,
        )
        assert result.valid
        assert result.extras.get("refreshed")

    @pytest.mark.asyncio
    async def test_expired_no_refresh(self):
        plugin = _make_plugin(supports_refresh=False)
        stored = {"access_token": "old"}
        expired = datetime.now(timezone.utc) - timedelta(hours=1)
        result = await CredentialManager.ensure_valid(
            plugin,
            1,
            stored,
            expires_at=expired,
        )
        assert not result.valid

    @pytest.mark.asyncio
    async def test_recently_validated_skips_revalidation(self):
        plugin = _make_plugin(validate_interval=600)
        stored = {"access_token": "valid_token"}
        recently = datetime.now(timezone.utc) - timedelta(seconds=60)
        result = await CredentialManager.ensure_valid(
            plugin,
            1,
            stored,
            last_validated=recently,
        )
        assert result.valid
        assert result.access_token == "valid_token"
        plugin.validate_credential.assert_not_called()

    @pytest.mark.asyncio
    async def test_validation_needed(self):
        plugin = _make_plugin(validate_interval=600)
        stored = {"access_token": "token123"}
        old = datetime.now(timezone.utc) - timedelta(hours=2)
        result = await CredentialManager.ensure_valid(
            plugin,
            1,
            stored,
            last_validated=old,
        )
        assert result.valid
        plugin.validate_credential.assert_awaited_once()


class TestHandleAuthFailure:
    @pytest.mark.asyncio
    async def test_non_auth_status(self):
        plugin = _make_plugin()
        result = await CredentialManager.handle_auth_failure(plugin, 1, {}, 500)
        assert result.valid

    @pytest.mark.asyncio
    async def test_401_with_refresh(self):
        plugin = _make_plugin(supports_refresh=True)
        stored = {"access_token": "old"}
        result = await CredentialManager.handle_auth_failure(plugin, 1, stored, 401)
        assert result.valid
        assert result.extras.get("refreshed")

    @pytest.mark.asyncio
    async def test_401_no_refresh(self):
        plugin = _make_plugin(supports_refresh=False)
        stored = {"access_token": "old"}
        result = await CredentialManager.handle_auth_failure(plugin, 1, stored, 401)
        assert not result.valid
        plugin.on_credential_expired.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_no_stored_credential(self):
        plugin = _make_plugin()
        result = await CredentialManager.handle_auth_failure(plugin, 1, None, 403)
        assert not result.valid
        plugin.on_credential_expired.assert_awaited_once()


class TestNeedsProactiveRefresh:
    def test_approaching_expiry(self):
        plugin = _make_plugin(ttl=3600)
        expires = datetime.now(timezone.utc) + timedelta(seconds=300)
        assert CredentialManager.needs_proactive_refresh(plugin, expires, None) is True

    def test_not_approaching_expiry(self):
        plugin = _make_plugin(ttl=3600, validate_interval=0)
        expires = datetime.now(timezone.utc) + timedelta(hours=2)
        recently = datetime.now(timezone.utc) - timedelta(seconds=10)
        assert CredentialManager.needs_proactive_refresh(plugin, expires, recently) is False

    def test_never_validated(self):
        plugin = _make_plugin(validate_interval=600)
        assert CredentialManager.needs_proactive_refresh(plugin, None, None) is True

    def test_recently_validated(self):
        plugin = _make_plugin(validate_interval=600, ttl=None)
        recently = datetime.now(timezone.utc) - timedelta(seconds=60)
        assert CredentialManager.needs_proactive_refresh(plugin, None, recently) is False
