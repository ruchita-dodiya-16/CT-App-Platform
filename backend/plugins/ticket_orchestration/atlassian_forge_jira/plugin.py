"""Atlassian Forge — Jira internal plugin.

This plugin is internal (not shown in the frontend) and is managed entirely
by the shared ``AtlassianForgePlugin`` (platform/atlassian_forge/).

It provides Jira-specific ticket operations (create, update, fetch, list
projects) using whichever auth mode the shared plugin established.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set

from plugins.base import CredentialPolicy, CredentialResult
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.ticket_orchestration.atlassian_forge_jira.client import JiraClient, JiraClientError
from plugins.ticket_orchestration.base_ticket import BaseTicketPlugin

logger = logging.getLogger(__name__)


class AtlassianForgeJiraPlugin(BaseTicketPlugin):
    """Internal Jira plugin backed by the Atlassian Forge shared plugin.

    Connection lifecycle (connect/disconnect) is managed by the parent
    ``AtlassianForgePlugin``.  This plugin only provides ticket operations.
    """

    plugin_id = "atlassian_forge_jira"
    display_name = "Atlassian Forge - Jira"
    category = PluginCategory.TICKET_ORCHESTRATION
    capabilities: Set[PluginCapability] = {
        PluginCapability.WEBHOOKS,
        PluginCapability.FETCH_TICKETS,
        PluginCapability.CREATE_TICKETS,
        PluginCapability.UPDATE_TICKETS,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.FORGE_SYSTEM_TOKEN,
        supports_refresh=False,
    )

    def _get_client(self, org_id: int) -> JiraClient:
        """Build a JiraClient from the stored plugin config."""
        row = self._get_plugin_config(org_id)
        if not row or row.status != "connected":
            raise JiraClientError("Plugin not connected for org_id=%s" % org_id)
        access_token = row.access_token or self._parent_access_token(org_id, row.provider_data or {})
        return JiraClient(
            provider_data=row.provider_data or {},
            access_token=access_token,
            org_id=org_id,
        )

    def _parent_access_token(self, org_id: int, provider_data: dict) -> str | None:
        """Use the shared Forge connection token when the child row is empty."""
        try:
            from database.db import get_db_session
            from database.repositories.plugin_repo import PluginConfigRepository

            child_installation = provider_data.get("forge_installation_id") or provider_data.get(
                "linked_installation_id"
            )
            with get_db_session() as session:
                parent = PluginConfigRepository(session).get_for_org(org_id, "atlassian_forge")
                if not parent or parent.status != "connected":
                    return None
                parent_data = parent.provider_data or {}
                parent_installation = parent_data.get("forge_installation_id") or parent_data.get(
                    "linked_installation_id"
                )
                if child_installation and parent_installation and child_installation != parent_installation:
                    return None
                return parent.access_token
        except Exception:
            logger.debug("jira_parent_token_lookup_failed org_id=%s", org_id, exc_info=True)
            return None

    # ── Ticket operations ─────────────────────────────────────────────

    async def create_ticket(
        self,
        org_id: int,
        project_key: str,
        summary: str,
        **kwargs: Any,
    ) -> dict:
        """Create a Jira issue as the bot user."""
        try:
            client = self._get_client(org_id)
        except JiraClientError as exc:
            return {"status": "error", "error": str(exc)}
        try:
            result = await client.create_issue(
                project_key=project_key,
                summary=summary,
                description=kwargs.get("description"),
                issue_type=kwargs.get("issue_type", "Task"),
                priority=kwargs.get("priority"),
                labels=kwargs.get("labels"),
                assignee_account_id=kwargs.get("assignee_account_id"),
                extra_fields=kwargs.get("extra_fields"),
            )
            return {
                "status": "created",
                "key": result.get("key"),
                "id": result.get("id"),
                "url": result.get("self"),
            }
        except JiraClientError as exc:
            logger.error("create_ticket failed org_id=%s project=%s: %s", org_id, project_key, exc)
            return {"status": "error", "error": str(exc)}

    async def list_projects(self, org_id: int) -> List[Dict[str, Any]]:
        """List Jira projects accessible to the bot user."""
        try:
            client = self._get_client(org_id)
            projects = await client.list_projects()
            return [
                {
                    "key": p.get("key"),
                    "name": p.get("name"),
                    "id": p.get("id"),
                    "project_type": p.get("projectTypeKey"),
                }
                for p in projects
            ]
        except JiraClientError as exc:
            # "No token available" / "not connected" means the org hasn't configured
            # Jira — expected configuration state, log at WARNING not ERROR.
            if "No token available" in str(exc) or "not connected" in str(exc):
                logger.warning("list_projects skipped org_id=%s: %s", org_id, exc)
            else:
                logger.error("list_projects failed org_id=%s: %s", org_id, exc)
            return []

    async def fetch_tickets(
        self,
        org_id: int,
        *,
        project_key: Optional[str] = None,
        jql: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Search/fetch Jira issues."""
        if not jql:
            jql = f"project = {project_key} ORDER BY created DESC" if project_key else "ORDER BY created DESC"
        try:
            client = self._get_client(org_id)
            issues = await client.search_issues(jql, max_results=limit)
            return [
                {
                    "key": i.get("key"),
                    "id": i.get("id"),
                    "summary": i.get("fields", {}).get("summary"),
                    "status": i.get("fields", {}).get("status", {}).get("name"),
                    "assignee": (i.get("fields", {}).get("assignee") or {}).get("displayName"),
                    "url": i.get("self"),
                }
                for i in issues
            ]
        except JiraClientError as exc:
            # "No token available" means the org hasn't configured Jira — expected.
            if "No token available" in str(exc) or "not connected" in str(exc):
                logger.warning("fetch_tickets skipped org_id=%s: %s", org_id, exc)
            else:
                logger.error("fetch_tickets failed org_id=%s: %s", org_id, exc)
            return []

    async def update_ticket(
        self,
        org_id: int,
        ticket_id: str,
        **kwargs: Any,
    ) -> dict:
        """Update a Jira issue."""
        client = self._get_client(org_id)
        try:
            result = await client.update_issue(
                ticket_id,
                summary=kwargs.get("summary"),
                status_transition_id=kwargs.get("status_transition_id"),
                fields=kwargs.get("fields"),
            )
            return {"status": "updated", **result}
        except JiraClientError as exc:
            logger.error("update_ticket failed org_id=%s key=%s: %s", org_id, ticket_id, exc)
            return {"status": "error", "error": str(exc)}

    # ── Event processing ──────────────────────────────────────────────

    async def process_normalized_event(self, org_id: int, event: Any) -> dict:
        """Handle a normalized Jira event dispatched from the shared plugin."""
        from plugins.ticket_orchestration.atlassian_forge_jira.events import dispatch_event

        return await dispatch_event(org_id, event)

    # ── Lifecycle (no-op — managed by shared plugin) ──────────────────

    async def connect(self, org_id: int, config: dict, *, user: Optional[dict] = None) -> dict:
        """No-op: connection is managed by AtlassianForgePlugin."""
        return {"status": "managed_by_parent", "plugin_id": self.plugin_id}

    async def disconnect(self, org_id: int, **_kwargs) -> None:
        """No-op: disconnection is managed by AtlassianForgePlugin."""

    async def health_check(self, org_id: int) -> dict:
        """Validate Jira connectivity."""
        try:
            client = self._get_client(org_id)
            info = await client.get_myself()
            return {
                "healthy": True,
                "brain_backfill_ready": True,
                "account_id": info.get("accountId"),
                "display_name": info.get("displayName"),
            }
        except Exception as exc:
            return {"healthy": False, "reason": str(exc)}

    async def ensure_credential_valid(self, org_id: int) -> CredentialResult:
        """Delegate credential resolution to the shared plugin's token manager."""
        from plugins.registry import PluginRegistry

        shared = PluginRegistry.get("atlassian_forge")
        if shared:
            return await shared.ensure_credential_valid(org_id)
        return CredentialResult(valid=False, error="shared_plugin_not_found")


plugin = AtlassianForgeJiraPlugin()
