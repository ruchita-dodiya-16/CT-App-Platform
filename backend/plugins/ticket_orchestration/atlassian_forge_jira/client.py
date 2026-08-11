"""Jira REST API client for the Atlassian Forge internal plugin.

Supports three auth modes depending on how the parent AtlassianForgePlugin
is connected:

- **forge**: uses ``appSystemToken`` from the ForgeTokenManager (bot identity)
- **oauth**: uses OAuth 2.0 access token from plugin_configs
- **pat**: uses PAT from plugin_configs against a Data Center instance

All API calls are made as the bot user / service account — never as the
authenticated platform user.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import httpx

from plugins.platform.atlassian_forge import get_forge_token_manager

logger = logging.getLogger(__name__)

_CLOUD_API_BASE = "https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/3"
_CLOUD_AGILE_BASE = "https://api.atlassian.com/ex/jira/{cloud_id}/rest/agile/1.0"
_DC_API_BASE = "{instance_url}/rest/api/2"


class JiraClient:
    """Jira REST API client with multi-auth support.

    Args:
        provider_data: The ``provider_data`` dict from the plugin_configs row.
        access_token: Stored OAuth/PAT access token (not used for forge mode).
        org_id: Organisation ID (for token manager lookup in forge mode).
    """

    def __init__(
        self,
        provider_data: Dict[str, Any],
        access_token: Optional[str] = None,
        org_id: Optional[int] = None,
    ) -> None:
        self._provider = provider_data
        self._stored_token = access_token
        self._org_id = org_id
        self._auth_mode = provider_data.get("auth_mode") or provider_data.get("deployment_type", "")
        self._token_manager = get_forge_token_manager()

    def _get_token(self) -> Optional[str]:
        """Resolve the current API token based on auth mode."""
        if self._auth_mode == "forge":
            installation_id = self._provider.get("forge_installation_id")
            if installation_id:
                return self._token_manager.get_token(installation_id) or self._stored_token
            return self._stored_token
        return self._stored_token

    def _build_base_url(self) -> str:
        if self._auth_mode in ("forge", "oauth"):
            cloud_id = self._provider.get("cloud_id", "")
            return _CLOUD_API_BASE.format(cloud_id=cloud_id)
        instance_url = self._provider.get("instance_url", "").rstrip("/")
        return _DC_API_BASE.format(instance_url=instance_url)

    def _headers(self, token: str) -> dict:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    async def get_myself(self) -> dict:
        """Return the current bot user's account info."""
        token = self._get_token()
        if not token:
            raise JiraClientError("No token available")
        base = self._build_base_url()
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(
                f"{base}/myself",
                headers=self._headers(token),
            )
            resp.raise_for_status()
            return resp.json()

    async def list_projects(self, max_results: int = 50) -> List[Dict[str, Any]]:
        """List Jira projects accessible to the bot user."""
        token = self._get_token()
        if not token:
            raise JiraClientError("No token available")
        base = self._build_base_url()
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(
                f"{base}/project/search",
                params={"maxResults": max_results, "orderBy": "name"},
                headers=self._headers(token),
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("values") or data.get("projects") or []

    async def create_issue(
        self,
        project_key: str,
        summary: str,
        *,
        description: Optional[str] = None,
        issue_type: str = "Task",
        priority: Optional[str] = None,
        labels: Optional[List[str]] = None,
        assignee_account_id: Optional[str] = None,
        extra_fields: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create a Jira issue as the bot user."""
        token = self._get_token()
        if not token:
            raise JiraClientError("No token available")
        base = self._build_base_url()

        fields: Dict[str, Any] = {
            "project": {"key": project_key},
            "summary": summary,
            "issuetype": {"name": issue_type},
        }
        if description:
            # Cloud uses Atlassian Document Format; DC uses plain text/wiki markup
            if self._auth_mode in ("forge", "oauth"):
                fields["description"] = {
                    "version": 1,
                    "type": "doc",
                    "content": [{"type": "paragraph", "content": [{"type": "text", "text": description}]}],
                }
            else:
                fields["description"] = description
        if priority:
            fields["priority"] = {"name": priority}
        if labels:
            fields["labels"] = labels
        if assignee_account_id:
            fields["assignee"] = {"accountId": assignee_account_id}
        if extra_fields:
            fields.update(extra_fields)

        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                f"{base}/issue",
                json={"fields": fields},
                headers=self._headers(token),
            )
            resp.raise_for_status()
            return resp.json()

    async def update_issue(
        self,
        issue_key: str,
        *,
        summary: Optional[str] = None,
        status_transition_id: Optional[str] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Update a Jira issue. Returns the updated issue key."""
        token = self._get_token()
        if not token:
            raise JiraClientError("No token available")
        base = self._build_base_url()

        update_fields: Dict[str, Any] = {}
        if summary:
            update_fields["summary"] = summary
        if fields:
            update_fields.update(fields)

        async with httpx.AsyncClient(timeout=20) as client:
            if update_fields:
                resp = await client.put(
                    f"{base}/issue/{issue_key}",
                    json={"fields": update_fields},
                    headers=self._headers(token),
                )
                resp.raise_for_status()

            if status_transition_id:
                resp = await client.post(
                    f"{base}/issue/{issue_key}/transitions",
                    json={"transition": {"id": status_transition_id}},
                    headers=self._headers(token),
                )
                resp.raise_for_status()

        return {"key": issue_key, "status": "updated"}

    async def get_issue(self, issue_key: str) -> Dict[str, Any]:
        """Fetch a single Jira issue."""
        token = self._get_token()
        if not token:
            raise JiraClientError("No token available")
        base = self._build_base_url()
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(
                f"{base}/issue/{issue_key}",
                headers=self._headers(token),
            )
            resp.raise_for_status()
            return resp.json()

    async def search_issues(
        self,
        jql: str,
        *,
        max_results: int = 50,
        fields: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Search issues using JQL."""
        token = self._get_token()
        if not token:
            raise JiraClientError("No token available")
        base = self._build_base_url()
        payload: Dict[str, Any] = {
            "jql": jql,
            "maxResults": max_results,
        }
        if fields:
            payload["fields"] = fields
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                f"{base}/search/jql",
                json=payload,
                headers=self._headers(token),
            )
            resp.raise_for_status()
            return resp.json().get("issues", [])


class JiraClientError(Exception):
    """Raised when a Jira API call cannot be made."""
