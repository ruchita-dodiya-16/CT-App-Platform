"""Tests for AtlassianForgeJiraPlugin — ticket operations."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.fixtures.forge_payloads import (
    FAKE_CLOUD_ID,
    FAKE_INSTALLATION_ID,
    FAKE_SYSTEM_TOKEN,
)

FAKE_ORG_ID = 42


@pytest.fixture
def jira_plugin():
    from plugins.ticket_orchestration.atlassian_forge_jira.plugin import AtlassianForgeJiraPlugin

    return AtlassianForgeJiraPlugin()


def _make_connected_row(auth_mode: str = "forge") -> MagicMock:
    row = MagicMock()
    row.status = "connected"
    row.access_token = FAKE_SYSTEM_TOKEN if auth_mode != "forge" else None
    row.provider_data = {
        "auth_mode": auth_mode,
        "cloud_id": FAKE_CLOUD_ID,
        "forge_installation_id": FAKE_INSTALLATION_ID,
    }
    return row


# ── Test: create_ticket ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_create_ticket_forge_mode(jira_plugin):
    mock_row = _make_connected_row("forge")
    mock_token_mgr = MagicMock()
    mock_token_mgr.get_token.return_value = FAKE_SYSTEM_TOKEN

    with (
        patch.object(jira_plugin, "_get_plugin_config", return_value=mock_row),
        patch(
            "plugins.ticket_orchestration.atlassian_forge_jira.client.get_forge_token_manager",
            return_value=mock_token_mgr,
        ),
        patch("plugins.ticket_orchestration.atlassian_forge_jira.client.httpx.AsyncClient") as mock_client_cls,
    ):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"key": "SEC-10", "id": "10001", "self": "https://..."}
        mock_resp.raise_for_status = MagicMock()
        mock_client = AsyncMock()
        mock_client_cls.return_value.__aenter__.return_value = mock_client
        mock_client.post.return_value = mock_resp

        result = await jira_plugin.create_ticket(
            FAKE_ORG_ID,
            "SEC",
            "Test security issue",
            description="Detailed description",
        )

    assert result["status"] == "created"
    assert result["key"] == "SEC-10"


@pytest.mark.asyncio
async def test_create_ticket_not_connected(jira_plugin):
    with patch.object(jira_plugin, "_get_plugin_config", return_value=None):
        result = await jira_plugin.create_ticket(FAKE_ORG_ID, "SEC", "Test")
    assert result["status"] == "error"


# ── Test: list_projects ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_list_projects_returns_list(jira_plugin):
    mock_row = _make_connected_row("forge")
    mock_token_mgr = MagicMock()
    mock_token_mgr.get_token.return_value = FAKE_SYSTEM_TOKEN

    projects_response = {
        "values": [
            {"key": "SEC", "name": "Security", "id": "1", "projectTypeKey": "software"},
            {"key": "OPS", "name": "Operations", "id": "2", "projectTypeKey": "service_desk"},
        ]
    }

    with (
        patch.object(jira_plugin, "_get_plugin_config", return_value=mock_row),
        patch(
            "plugins.ticket_orchestration.atlassian_forge_jira.client.get_forge_token_manager",
            return_value=mock_token_mgr,
        ),
        patch("plugins.ticket_orchestration.atlassian_forge_jira.client.httpx.AsyncClient") as mock_client_cls,
    ):
        mock_resp = MagicMock()
        mock_resp.json.return_value = projects_response
        mock_resp.raise_for_status = MagicMock()
        mock_client = AsyncMock()
        mock_client_cls.return_value.__aenter__.return_value = mock_client
        mock_client.get.return_value = mock_resp

        projects = await jira_plugin.list_projects(FAKE_ORG_ID)

    assert len(projects) == 2
    assert projects[0]["key"] == "SEC"


# ── Test: connect/disconnect are no-ops ──────────────────────────────────────


@pytest.mark.asyncio
async def test_connect_is_noop(jira_plugin):
    result = await jira_plugin.connect(FAKE_ORG_ID, {})
    assert result["status"] == "managed_by_parent"


@pytest.mark.asyncio
async def test_disconnect_is_noop(jira_plugin):
    await jira_plugin.disconnect(FAKE_ORG_ID)  # should not raise


# ── Test: health_check ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_health_check_not_connected(jira_plugin):
    with patch.object(jira_plugin, "_get_plugin_config", return_value=None):
        result = await jira_plugin.health_check(FAKE_ORG_ID)
    assert result["healthy"] is False


# ── Sentry noise-reduction: "no token" paths log at WARNING (CT-DEV-8P/8N) ───


@pytest.mark.asyncio
async def test_list_projects_no_token_returns_empty_and_warns(jira_plugin):
    """list_projects must return [] and log at WARNING (not ERROR) when Jira
    is not connected (CT-DEV-8P)."""
    from plugins.ticket_orchestration.atlassian_forge_jira.plugin import JiraClientError

    with (
        patch.object(
            jira_plugin,
            "_get_client",
            side_effect=JiraClientError("No token available for org_id=42"),
        ),
        patch("plugins.ticket_orchestration.atlassian_forge_jira.plugin.logger") as mock_log,
    ):
        result = await jira_plugin.list_projects(FAKE_ORG_ID)

    assert result == []
    mock_log.warning.assert_called_once()
    mock_log.error.assert_not_called()


@pytest.mark.asyncio
async def test_list_projects_unexpected_error_logs_at_error(jira_plugin):
    """Unexpected errors in list_projects must still propagate as ERROR."""
    from plugins.ticket_orchestration.atlassian_forge_jira.plugin import JiraClientError

    with (
        patch.object(
            jira_plugin,
            "_get_client",
            side_effect=JiraClientError("unexpected timeout"),
        ),
        patch("plugins.ticket_orchestration.atlassian_forge_jira.plugin.logger") as mock_log,
    ):
        result = await jira_plugin.list_projects(FAKE_ORG_ID)

    assert result == []
    mock_log.error.assert_called_once()
    mock_log.warning.assert_not_called()


@pytest.mark.asyncio
async def test_fetch_tickets_no_token_returns_empty_and_warns(jira_plugin):
    """fetch_tickets must return [] and log at WARNING when Jira is not
    connected (CT-DEV-8N)."""
    from plugins.ticket_orchestration.atlassian_forge_jira.plugin import JiraClientError

    with (
        patch.object(
            jira_plugin,
            "_get_client",
            side_effect=JiraClientError("Plugin not connected for org_id=42"),
        ),
        patch("plugins.ticket_orchestration.atlassian_forge_jira.plugin.logger") as mock_log,
    ):
        result = await jira_plugin.fetch_tickets(FAKE_ORG_ID, project_key="SEC")

    assert result == []
    mock_log.warning.assert_called_once()
    mock_log.error.assert_not_called()
