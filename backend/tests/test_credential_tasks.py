"""Tests for tasks.credential_tasks module."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

import pytest


def _make_config(plugin_id="slack", org_id=1):
    cfg = MagicMock()
    cfg.plugin_id = plugin_id
    cfg.org_id = org_id
    cfg.status = "connected"
    cfg.credentials = None
    cfg.credential_expires_at = None
    cfg.credential_last_validated = None
    cfg.credential_status = None
    cfg.credential_error = None
    return cfg


class TestMaintainPluginCredentials:
    @patch("database.db.SessionLocal")
    def test_no_connected_plugins(self, mock_session_cls):
        db = MagicMock()
        mock_session_cls.return_value = db
        db.query.return_value.filter.return_value.all.return_value = []

        from tasks.credential_tasks import maintain_plugin_credentials

        result = maintain_plugin_credentials()

        assert result["refreshed"] == 0
        assert result["failed"] == 0
        assert result["total"] == 0
        db.close.assert_called_once()

    @patch("plugins.registry.PluginRegistry")
    @patch("database.db.SessionLocal")
    def test_plugin_not_in_registry_skipped(self, mock_session_cls, mock_registry):
        db = MagicMock()
        mock_session_cls.return_value = db
        cfg = _make_config()
        db.query.return_value.filter.return_value.all.return_value = [cfg]
        mock_registry.get.return_value = None

        from tasks.credential_tasks import maintain_plugin_credentials

        result = maintain_plugin_credentials()

        assert result["refreshed"] == 0
        assert result["total"] == 1
        db.close.assert_called_once()

    @patch("services.credential_manager.CredentialManager")
    @patch("plugins.registry.PluginRegistry")
    @patch("database.db.SessionLocal")
    def test_no_refresh_needed(self, mock_session_cls, mock_registry, mock_cm):
        db = MagicMock()
        mock_session_cls.return_value = db
        cfg = _make_config()
        db.query.return_value.filter.return_value.all.return_value = [cfg]
        plugin = MagicMock()
        mock_registry.get.return_value = plugin
        mock_cm.needs_proactive_refresh.return_value = False

        from tasks.credential_tasks import maintain_plugin_credentials

        result = maintain_plugin_credentials()

        assert result["refreshed"] == 0
        assert result["failed"] == 0
        db.close.assert_called_once()

    @patch("services.credential_manager.CredentialManager")
    @patch("plugins.registry.PluginRegistry")
    @patch("database.db.SessionLocal")
    def test_refresh_with_error(self, mock_session_cls, mock_registry, mock_cm):
        db = MagicMock()
        mock_session_cls.return_value = db
        cfg = _make_config()
        db.query.return_value.filter.return_value.all.return_value = [cfg]
        plugin = MagicMock()
        mock_registry.get.return_value = plugin
        mock_cm.needs_proactive_refresh.return_value = True

        with (
            patch("tasks.credential_tasks._gather_credential_checks") as mock_gather,
            patch("tasks.credential_tasks.asyncio") as mock_asyncio,
        ):
            loop = MagicMock()
            mock_asyncio.new_event_loop.return_value = loop
            loop.run_until_complete.return_value = [RuntimeError("fail")]

            from tasks.credential_tasks import maintain_plugin_credentials

            result = maintain_plugin_credentials()

            assert result["failed"] == 1
            assert cfg.credential_status == "error"
            db.close.assert_called_once()

    @patch("services.credential_manager.CredentialManager")
    @patch("plugins.registry.PluginRegistry")
    @patch("database.db.SessionLocal")
    def test_refresh_with_encrypted_credentials(self, mock_session_cls, mock_registry, mock_cm):
        """Covers lines 54-56: credentials field is present and decrypts to JSON."""
        db = MagicMock()
        mock_session_cls.return_value = db
        cfg = _make_config()
        cfg.credentials = "encrypted_blob"
        db.query.return_value.filter.return_value.all.return_value = [cfg]
        plugin = MagicMock()
        mock_registry.get.return_value = plugin
        mock_cm.needs_proactive_refresh.return_value = True

        with (
            patch("tasks.credential_tasks._gather_credential_checks") as mock_gather,
            patch("tasks.credential_tasks.asyncio") as mock_asyncio,
            patch("core.security.decrypt_field", return_value='{"access_token": "tok"}'),
        ):
            import json

            loop = MagicMock()
            mock_asyncio.new_event_loop.return_value = loop
            valid_result = MagicMock()
            valid_result.valid = True
            valid_result.extras = {}
            loop.run_until_complete.return_value = [valid_result]

            from tasks.credential_tasks import maintain_plugin_credentials

            result = maintain_plugin_credentials()

            assert result["refreshed"] == 1
            assert cfg.credential_status == "valid"

    @patch("services.credential_manager.CredentialManager")
    @patch("plugins.registry.PluginRegistry")
    @patch("database.db.SessionLocal")
    def test_credentials_decryption_failure_falls_back(self, mock_session_cls, mock_registry, mock_cm):
        """Covers line 58: decrypt fails → fallback to raw token."""
        db = MagicMock()
        mock_session_cls.return_value = db
        cfg = _make_config()
        cfg.credentials = "raw_or_broken"
        db.query.return_value.filter.return_value.all.return_value = [cfg]
        plugin = MagicMock()
        mock_registry.get.return_value = plugin
        mock_cm.needs_proactive_refresh.return_value = True

        with (
            patch("tasks.credential_tasks._gather_credential_checks") as mock_gather,
            patch("tasks.credential_tasks.asyncio") as mock_asyncio,
            patch("core.security.decrypt_field", side_effect=Exception("decrypt error")),
        ):
            loop = MagicMock()
            mock_asyncio.new_event_loop.return_value = loop
            valid_result = MagicMock()
            valid_result.valid = True
            valid_result.extras = {}
            loop.run_until_complete.return_value = [valid_result]

            from tasks.credential_tasks import maintain_plugin_credentials

            result = maintain_plugin_credentials()
            assert result["refreshed"] == 1

    @patch("services.credential_manager.CredentialManager")
    @patch("plugins.registry.PluginRegistry")
    @patch("database.db.SessionLocal")
    def test_valid_result_with_credential_refresh(self, mock_session_cls, mock_registry, mock_cm):
        """Covers lines 96-101: valid result with new_credentials + TTL."""
        db = MagicMock()
        mock_session_cls.return_value = db
        cfg = _make_config()
        db.query.return_value.filter.return_value.all.return_value = [cfg]
        plugin = MagicMock()
        plugin.credential_policy.ttl_seconds = 3600
        mock_registry.get.return_value = plugin
        mock_cm.needs_proactive_refresh.return_value = True

        with (
            patch("tasks.credential_tasks._gather_credential_checks") as mock_gather,
            patch("tasks.credential_tasks.asyncio") as mock_asyncio,
            patch("core.security.encrypt_field", return_value="encrypted"),
            patch("shared.datetime_utils.add_seconds", return_value=None),
        ):
            loop = MagicMock()
            mock_asyncio.new_event_loop.return_value = loop
            valid_result = MagicMock()
            valid_result.valid = True
            valid_result.extras = {"refreshed": True, "new_credentials": {"access_token": "new_tok"}}
            loop.run_until_complete.return_value = [valid_result]

            from tasks.credential_tasks import maintain_plugin_credentials

            result = maintain_plugin_credentials()
            assert result["refreshed"] == 1
            assert cfg.credentials == "encrypted"

    @patch("services.credential_manager.CredentialManager")
    @patch("plugins.registry.PluginRegistry")
    @patch("database.db.SessionLocal")
    def test_invalid_result_marks_config_invalid(self, mock_session_cls, mock_registry, mock_cm):
        """Covers lines 103-106: result.valid=False → invalid status."""
        db = MagicMock()
        mock_session_cls.return_value = db
        cfg = _make_config()
        db.query.return_value.filter.return_value.all.return_value = [cfg]
        plugin = MagicMock()
        mock_registry.get.return_value = plugin
        mock_cm.needs_proactive_refresh.return_value = True

        with (
            patch("tasks.credential_tasks._gather_credential_checks") as mock_gather,
            patch("tasks.credential_tasks.asyncio") as mock_asyncio,
        ):
            loop = MagicMock()
            mock_asyncio.new_event_loop.return_value = loop
            invalid_result = MagicMock()
            invalid_result.valid = False
            invalid_result.error = "token_expired"
            loop.run_until_complete.return_value = [invalid_result]

            from tasks.credential_tasks import maintain_plugin_credentials

            result = maintain_plugin_credentials()

            assert result["failed"] == 1
            assert cfg.credential_status == "invalid"
            assert cfg.credential_error == "token_expired"
