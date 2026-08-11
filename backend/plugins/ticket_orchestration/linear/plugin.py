"""Linear ticket orchestration plugin.

Linear uses OAuth 2.0 (server-side only, no PKCE required) and an exclusively
GraphQL API.  Two auth modes are supported:

  app      — OAuth actor=app; actions attributed to the CognitivTrust application.
             Webhooks are configured at the OAuth app level in Linear; no
             webhookCreate calls are made from this plugin.  Recommended for
             cloud-hosted deployments.

  api_key  — Personal API key from a dedicated Linear service account.
             Suitable for on-premises deployments where the OAuth callback URL
             is not reachable from the internet.  Webhooks must be configured
             manually on the Linear workspace; the signing secret is stored
             per-org in provider_data.webhook_secret.

Key facts:
  • API endpoint:    https://api.linear.app/graphql
  • OAuth authorize: https://linear.app/oauth/authorize
  • Token endpoint:  https://api.linear.app/oauth/token
  • Token revoke:    https://api.linear.app/oauth/revoke
  • Token expiry:    OAuth access tokens expire ~24h (April 2026); rotating
                     refresh tokens.  API keys do not expire.
  • Rate limit:      5 000 req/hr (OAuth); leaky bucket
  • Pagination:      Relay-style (first/after + pageInfo.hasNextPage)
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import UTC, datetime
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException

from core.config import get_settings
from plugins.base import CredentialPolicy
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.ticket_orchestration.base_ticket import BaseTicketPlugin

logger = logging.getLogger(__name__)

LINEAR_GRAPHQL = "https://api.linear.app/graphql"
LINEAR_AUTH_URL = "https://linear.app/oauth/authorize"
LINEAR_TOKEN_URL = "https://api.linear.app/oauth/token"
LINEAR_REVOKE_URL = "https://api.linear.app/oauth/revoke"

LINEAR_SCOPES = "read,write,issues:create,app:assignable,app:mentionable"

# Webhook resource types to subscribe
WEBHOOK_RESOURCE_TYPES = [
    "Issue",
    "IssueLabel",
    "Comment",
    "Project",
    "Cycle",
    "Document",
    "User",
]

_EVENT_MAP: Dict[str, Dict[str, tuple]] = {
    "Issue": {
        "create": ("ticket", "created"),
        "update": ("ticket", "updated"),
        "remove": ("ticket", "deleted"),
    },
    "Comment": {
        "create": ("comment", "created"),
        "update": ("comment", "updated"),
        "remove": ("comment", "deleted"),
    },
    "Project": {
        "create": ("project_mgmt", "created"),
        "update": ("project_mgmt", "updated"),
        "remove": ("project_mgmt", "deleted"),
    },
    "Cycle": {
        "create": ("sprint", "created"),
        "update": ("sprint", "updated"),
        "remove": ("sprint", "deleted"),
    },
    "Document": {
        "create": ("page", "created"),
        "update": ("page", "updated"),
        "remove": ("page", "deleted"),
    },
    "AgentSessionEvent": {
        "created": ("agent_session", "created"),
        "prompted": ("agent_session", "prompted"),
    },
    "OAuthApp": {
        "revoked": ("oauth", "revoked"),
    },
}


def _validate_webhook_timestamp(payload: dict) -> bool:
    """Return True if webhookTimestamp is within 60 seconds of now.

    Linear sends webhookTimestamp as a UNIX millisecond timestamp.
    Returns True (allow) if the timestamp is missing (dev mode) or within window.
    """
    import time

    ts = payload.get("webhookTimestamp")
    if ts is None:
        return True  # Missing timestamp — allow (dev payloads may lack it)
    try:
        age_seconds = abs(time.time() - int(ts) / 1000)
        return age_seconds <= 60
    except (ValueError, TypeError):
        return True  # Malformed timestamp — allow


def _linear_event_time(data: dict) -> str:
    return (
        data.get("updatedAt")
        or data.get("createdAt")
        or datetime.now(UTC).isoformat()
    )


def _linear_actor(payload: dict, data: dict) -> str:
    actor = payload.get("actor") or data.get("creator") or data.get("assignee") or {}
    if isinstance(actor, dict):
        return str(actor.get("name") or actor.get("displayName") or actor.get("id") or "unknown")
    return str(actor or "unknown")


def _linear_labels(data: dict) -> list[str]:
    labels = data.get("labels") or {}
    if isinstance(labels, dict):
        return [
            str(node.get("name"))
            for node in labels.get("nodes") or []
            if isinstance(node, dict) and node.get("name")
        ]
    if isinstance(labels, list):
        return [
            str(label.get("name") if isinstance(label, dict) else label)
            for label in labels
            if label
        ]
    return []


def _emit_linear_issue_to_brain(org_id: Optional[int], payload: dict, data: dict, action: str) -> None:
    if not org_id or action not in {"create", "update", "remove"}:
        return
    try:
        from services.brain_bridge import fork_emit_raw_ticket
    except Exception:
        logger.debug("linear.brain_ticket_emit_unavailable", exc_info=True)
        return

    state = data.get("state") if isinstance(data.get("state"), dict) else {}
    assignee = data.get("assignee") if isinstance(data.get("assignee"), dict) else {}
    team = data.get("team") if isinstance(data.get("team"), dict) else {}
    identifier = str(data.get("identifier") or data.get("id") or "")
    if not identifier:
        return
    fork_emit_raw_ticket(
        {
            "org_id": org_id,
            "kind": {
                "create": "ticket_created",
                "update": "ticket_updated",
                "remove": "ticket_closed",
            }[action],
            "event_time": _linear_event_time(data),
            "actor": _linear_actor(payload, data),
            "repo": "",
            "source": "linear",
            "external_id": identifier,
            "payload": {
                "title": str(data.get("title") or identifier),
                "summary": data.get("description"),
                "status": state.get("name"),
                "priority": str(data.get("priority")) if data.get("priority") is not None else None,
                "assignee": assignee.get("name"),
                "labels": _linear_labels(data),
                "components": [team.get("key")] if team.get("key") else [],
                "url": data.get("url"),
            },
            "raw": payload,
        }
    )


async def _emit_linear_issue_to_brain_async(org_id: Optional[int], data: dict, action: str) -> None:
    if not org_id or action not in {"create", "update", "remove"}:
        return
    state = data.get("state") if isinstance(data.get("state"), dict) else {}
    assignee = data.get("assignee") if isinstance(data.get("assignee"), dict) else {}
    team = data.get("team") if isinstance(data.get("team"), dict) else {}
    identifier = str(data.get("identifier") or data.get("id") or "")
    if not identifier:
        return
    payload = {
        "org_id": org_id,
        "kind": {
            "create": "ticket_created",
            "update": "ticket_updated",
            "remove": "ticket_closed",
        }[action],
        "event_time": _linear_event_time(data),
        "actor": "linear_plugin",
        "repo": "",
        "source": "linear",
        "external_id": identifier,
        "payload": {
            "title": str(data.get("title") or identifier),
            "summary": data.get("description"),
            "status": state.get("name"),
            "priority": str(data.get("priority")) if data.get("priority") is not None else None,
            "assignee": assignee.get("name"),
            "labels": _linear_labels(data),
            "components": [team.get("key")] if team.get("key") else [],
            "url": data.get("url"),
        },
        "raw": {"source": "linear_plugin", "action": action, "data": data},
    }
    try:
        from services.brain_bridge.client import bridge_producer

        producer = await bridge_producer()
        if producer is not None:
            await producer.send_and_wait("raw.ticket", value=payload, key=org_id)
    except Exception:
        logger.debug("linear.brain_ticket_emit_failed", exc_info=True)


def _emit_linear_document_to_brain(org_id: Optional[int], payload: dict, data: dict, action: str) -> None:
    if not org_id or action not in {"create", "update", "remove"}:
        return
    try:
        from services.brain_bridge import fork_emit_raw_docs
    except Exception:
        logger.debug("linear.brain_docs_emit_unavailable", exc_info=True)
        return

    external_id = str(data.get("id") or "")
    if not external_id:
        return
    fork_emit_raw_docs(
        {
            "org_id": org_id,
            "kind": {
                "create": "document_created",
                "update": "document_updated",
                "remove": "document_deleted",
            }[action],
            "event_time": _linear_event_time(data),
            "actor": _linear_actor(payload, data),
            "repo": "",
            "source": "linear",
            "external_id": external_id,
            "payload": {
                "title": str(data.get("title") or data.get("name") or external_id),
                "summary": data.get("description"),
                "authors": [],
                "tags": ["linear_document"],
                "body_excerpt": data.get("content") or data.get("description"),
                "url": data.get("url"),
            },
            "raw": payload,
        }
    )


# ── GraphQL queries / mutations ────────────────────────────────────────────────

_VIEWER_QUERY = """
query { viewer { id name email organization { id name urlKey } } }
"""

_TEAMS_QUERY = """
query Teams($after: String) {
  teams(first: 50, after: $after) {
    nodes { id name key description }
    pageInfo { hasNextPage endCursor }
  }
}
"""

_ISSUES_QUERY = """
query Issues($filter: IssueFilter, $after: String) {
  issues(first: 50, after: $after, filter: $filter) {
    nodes {
      id identifier title url state { name } priority
      assignee { id name } team { id key }
      createdAt updatedAt
    }
    pageInfo { hasNextPage endCursor }
  }
}
"""

_CYCLES_QUERY = """
query Cycles($teamId: String!) {
  team(id: $teamId) {
    cycles(first: 50) {
      nodes { id name number startsAt endsAt completedAt }
    }
  }
}
"""

_CREATE_ISSUE_MUTATION = """
mutation CreateIssue($input: IssueCreateInput!) {
  issueCreate(input: $input) {
    success issue { id identifier title url }
  }
}
"""

_UPDATE_ISSUE_MUTATION = """
mutation UpdateIssue($id: String!, $input: IssueUpdateInput!) {
  issueUpdate(id: $id, input: $input) {
    success issue { id identifier title }
  }
}
"""

_CREATE_WEBHOOK_MUTATION = """
mutation WebhookCreate($input: WebhookCreateInput!) {
  webhookCreate(input: $input) {
    success
    webhook { id enabled secret resourceTypes url }
  }
}
"""

_DELETE_WEBHOOK_MUTATION = """
mutation WebhookDelete($id: String!) {
  webhookDelete(id: $id) { success }
}
"""

_LIST_TEAMS_QUERY = """
query { teams { nodes { id name key } } }
"""

_ISSUE_STATES_QUERY = """
query States($teamId: String!) {
  team(id: $teamId) {
    states { nodes { id name type } }
  }
}
"""


# ── Thin async GraphQL client ─────────────────────────────────────────────────


class _LinearApiClient:
    def __init__(self, access_token: str) -> None:
        self._token = access_token
        self._headers = {
            "Authorization": access_token,
            "Content-Type": "application/json",
        }

    async def _execute(self, query: str, variables: Optional[dict] = None) -> dict:
        payload = {"query": query, "variables": variables or {}}
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(LINEAR_GRAPHQL, headers=self._headers, json=payload)
            r.raise_for_status()
            data = r.json()
        errors = data.get("errors")
        if errors:
            msg = "; ".join(e.get("message", "") for e in errors)
            raise RuntimeError(f"Linear GraphQL error: {msg}")
        return data.get("data", {})

    async def get_viewer(self) -> dict:
        data = await self._execute(_VIEWER_QUERY)
        return data.get("viewer", {})

    async def list_teams(self) -> list:
        data = await self._execute(_LIST_TEAMS_QUERY)
        return data.get("teams", {}).get("nodes", [])

    async def list_issues(self, filter_: Optional[dict] = None) -> list:
        all_issues: list = []
        cursor: Optional[str] = None
        while True:
            variables: dict = {"filter": filter_ or {}}
            if cursor:
                variables["after"] = cursor
            data = await self._execute(_ISSUES_QUERY, variables)
            issues_conn = data.get("issues", {})
            nodes = issues_conn.get("nodes", [])
            all_issues.extend(nodes)
            page_info = issues_conn.get("pageInfo", {})
            if not page_info.get("hasNextPage"):
                break
            cursor = page_info.get("endCursor")
        return all_issues

    async def create_issue(
        self,
        team_id: str,
        title: str,
        *,
        description: Optional[str] = None,
        priority: Optional[int] = None,
        assignee_id: Optional[str] = None,
        label_ids: Optional[list] = None,
        state_id: Optional[str] = None,
    ) -> dict:
        inp: dict = {"teamId": team_id, "title": title}
        if description:
            inp["description"] = description
        if priority is not None:
            inp["priority"] = priority
        if assignee_id:
            inp["assigneeId"] = assignee_id
        if label_ids:
            inp["labelIds"] = label_ids
        if state_id:
            inp["stateId"] = state_id
        data = await self._execute(_CREATE_ISSUE_MUTATION, {"input": inp})
        result = data.get("issueCreate", {})
        if not result.get("success"):
            raise RuntimeError("Linear issueCreate returned success=false")
        return result.get("issue", {})

    async def update_issue(self, issue_id: str, fields: dict) -> dict:
        data = await self._execute(_UPDATE_ISSUE_MUTATION, {"id": issue_id, "input": fields})
        result = data.get("issueUpdate", {})
        if not result.get("success"):
            raise RuntimeError("Linear issueUpdate returned success=false")
        return result.get("issue", {})

    async def list_cycles(self, team_id: str) -> list:
        data = await self._execute(_CYCLES_QUERY, {"teamId": team_id})
        return data.get("team", {}).get("cycles", {}).get("nodes", [])

    async def list_states(self, team_id: str) -> list:
        data = await self._execute(_ISSUE_STATES_QUERY, {"teamId": team_id})
        return data.get("team", {}).get("states", {}).get("nodes", [])

    async def create_webhook(self, url: str, resource_types: list, *, team_id: Optional[str] = None) -> dict:
        inp: dict = {"url": url, "resourceTypes": resource_types, "enabled": True}
        if team_id:
            inp["teamId"] = team_id
        data = await self._execute(_CREATE_WEBHOOK_MUTATION, {"input": inp})
        result = data.get("webhookCreate", {})
        if not result.get("success"):
            raise RuntimeError("Linear webhookCreate returned success=false")
        return result.get("webhook", {})

    async def delete_webhook(self, webhook_id: str) -> None:
        await self._execute(_DELETE_WEBHOOK_MUTATION, {"id": webhook_id})


# ── OAuth helpers ─────────────────────────────────────────────────────────────


async def _exchange_code(code: str, redirect_uri: str) -> dict:
    settings = get_settings()
    payload = {
        "grant_type": "authorization_code",
        "client_id": settings.LINEAR_CLIENT_ID,
        "client_secret": settings.LINEAR_CLIENT_SECRET,
        "redirect_uri": redirect_uri,
        "code": code,
    }
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(
            LINEAR_TOKEN_URL,
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        r.raise_for_status()
        return r.json()


async def _revoke_token(access_token: str) -> None:
    settings = get_settings()
    async with httpx.AsyncClient(timeout=10) as client:
        await client.post(
            LINEAR_REVOKE_URL,
            data={"client_id": settings.LINEAR_CLIENT_ID, "access_token": access_token},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )


# ── Plugin ────────────────────────────────────────────────────────────────────


class LinearPlugin(BaseTicketPlugin):
    """Linear integration — OAuth 2.0 + GraphQL API + HMAC-signed webhooks."""

    plugin_id = "linear"
    display_name = "Linear"
    category = PluginCategory.TICKET_ORCHESTRATION
    icon_url = "/static/plugin-icons/linear.svg"
    color = "#222326"
    description = "Connect Linear for issue tracking, cycle velocity metrics, and automated triage workflows."
    capabilities: Set[PluginCapability] = {
        PluginCapability.OAUTH,
        PluginCapability.WEBHOOKS,
        PluginCapability.FETCH_TICKETS,
        PluginCapability.CREATE_TICKETS,
        PluginCapability.UPDATE_TICKETS,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.OAUTH,
        supports_refresh=True,
        ttl_seconds=86400,  # Linear access tokens expire in ~24h
        validate_interval=3600,
    )
    config_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "default_team_id": {"type": "string", "description": "Default team for new issues"},
        },
    }

    # ── OAuth install URL ─────────────────────────────────────────────

    def get_oauth_install_url(self, redirect_uri: str, state: str) -> str:
        settings = get_settings()
        params = {
            "client_id": settings.LINEAR_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": LINEAR_SCOPES,
            "state": state,
            "prompt": "consent",
            "actor": "app",
        }
        return f"{LINEAR_AUTH_URL}?{urlencode(params)}"

    # ── OAuth code exchange ────────────────────────────────────────────

    async def exchange_oauth_code(self, code: str, redirect_uri: str) -> Dict[str, Any]:
        """Exchange an authorization code for an access token.

        Called by the generic OAuth callback route before ``connect()``.
        Returns tokens including refresh_token and expires_in (Linear tokens expire ~24h).
        """
        tokens = await _exchange_code(code, redirect_uri)
        return {
            "access_token": tokens.get("access_token", ""),
            "refresh_token": tokens.get("refresh_token", ""),
            "expires_in": tokens.get("expires_in"),
            "scope": tokens.get("scope", ""),
            "token_type": tokens.get("token_type", "Bearer"),
        }

    # ── connect ───────────────────────────────────────────────────────

    async def connect(self, org_id: int, config: dict, *, user: Optional[dict] = None) -> dict:
        """Connect Linear for an org.

        Two paths based on deployment mode:

        Cloud (OAuth App mode):
            ``{"access_token": "...", "refresh_token": "...", "expires_in": ...}``
            from the pre-exchanged token in the OAuth callback.

        On-prem (API Key mode):
            ``{"api_key": "lin_api_...", "webhook_secret": "..."}``
            submitted directly from the form.
        """
        if get_settings().is_on_prem:
            return await self._connect_api_key(org_id, config, user=user)
        return await self._connect_oauth_app(org_id, config, user=user)

    async def _connect_api_key(self, org_id: int, config: dict, *, user: Optional[dict] = None) -> dict:
        """Connect using a Linear Personal API key (on-prem / manual mode)."""
        api_key = (config.get("api_key") or "").strip()
        if not api_key:
            raise HTTPException(
                status_code=400,
                detail="api_key is required for on-prem Linear connection.",
            )

        # Validate key by fetching viewer
        api = _LinearApiClient(api_key)
        try:
            viewer = await api.get_viewer()
        except Exception as exc:
            raise ValueError(f"Could not authenticate with the provided API key: {exc}") from exc

        workspace_name = viewer.get("organization", {}).get("name", "")
        workspace_slug = viewer.get("organization", {}).get("urlKey", "")
        workspace_id = viewer.get("organization", {}).get("id", "")
        account_name = viewer.get("name", "")
        teams = await api.list_teams()

        webhook_secret = config.get("webhook_secret", "").strip()

        result = self.persist_connection(
            org_id,
            access_token=api_key,
            refresh_token="",
            integration_identifier=workspace_name or workspace_slug,
            config={
                "default_team_id": (config.get("default_team_id", teams[0]["id"] if teams else "")),
            },
            provider_data={
                "auth_mode": "api_key",
                "webhook_mode": "manual",
                "workspace_id": workspace_id,
                "workspace_name": workspace_name,
                "workspace_slug": workspace_slug,
                "account_name": account_name,
                "webhook_secret": webhook_secret,
                "teams": teams,
            },
            connected_by=user["id"] if user else None,
        )

        # Store secrets in BYO config so _get_api_key can load them in on-prem mode
        secret_payload: dict = {"api_key": api_key}
        if webhook_secret:
            secret_payload["webhook_secret"] = webhook_secret
        self._save_secret_config(
            org_id,
            secrets=secret_payload,
            public={
                "linear_user_id": viewer.get("id", ""),
                "linear_email": viewer.get("email", ""),
            },
        )

        logger.info(
            "linear.connected (api_key mode)",
            extra={"org_id": org_id, "workspace": workspace_name},
        )

        response: dict = {
            "status": "connected",
            "auth_mode": "api_key",
            "workspace": workspace_name,
            **result,
        }
        if not webhook_secret:
            response["warning"] = (
                "No webhook signing secret provided. "
                "Webhook signature verification is disabled. "
                "Configure webhooks manually in Linear and enter the signing secret."
            )
        return response

    async def _connect_oauth_app(self, org_id: int, config: dict, *, user: Optional[dict] = None) -> dict:
        """Connect using OAuth actor=app (cloud / managed mode)."""
        from datetime import datetime, timedelta, timezone

        settings = get_settings()
        access_token = config.get("access_token", "")

        if not access_token:
            # Backward-compat: exchange inline if code provided
            code = config.get("code", "")
            if not code:
                raise HTTPException(
                    status_code=400,
                    detail="Either 'access_token' or 'code' is required to complete the OAuth connection.",
                )
            redirect_uri = config.get("redirect_uri") or settings.LINEAR_OAUTH_CALLBACK_URL
            tokens = await _exchange_code(code, redirect_uri)
            access_token = tokens["access_token"]
            config = {**config, **tokens}

        if not settings.LINEAR_WEBHOOK_SECRET:
            logger.warning(
                "linear.connect: LINEAR_WEBHOOK_SECRET is not set — "
                "webhook signature verification will be skipped; "
                "set it to the signing secret from the Linear OAuth app settings",
                extra={"org_id": org_id},
            )

        api = _LinearApiClient(access_token)
        viewer = await api.get_viewer()
        workspace_name = viewer.get("organization", {}).get("name", "")
        workspace_slug = viewer.get("organization", {}).get("urlKey", "")
        workspace_id = viewer.get("organization", {}).get("id", "")
        app_user_id = viewer.get("id", "")

        teams = await api.list_teams()

        expires_in = config.get("expires_in")
        expires_at = None
        if expires_in:
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))

        result = self.persist_connection(
            org_id,
            access_token=access_token,
            refresh_token=config.get("refresh_token", ""),
            integration_identifier=workspace_name or workspace_slug,
            config={
                "default_team_id": (config.get("default_team_id", teams[0]["id"] if teams else "")),
            },
            provider_data={
                "auth_mode": "app",
                "webhook_mode": "oauth_app",
                "workspace_id": workspace_id,
                "workspace_name": workspace_name,
                "workspace_slug": workspace_slug,
                "app_user_id": app_user_id,
                "teams": teams,
            },
            connected_by=user["id"] if user else None,
        )

        if expires_at:
            self.update_credential_status(org_id, status="connected", expires_at=expires_at)

        logger.info(
            "linear.connected (app mode)",
            extra={"org_id": org_id, "workspace": workspace_name},
        )

        response: dict = {
            "status": "connected",
            "auth_mode": "app",
            "workspace": workspace_name,
            **result,
        }
        if not settings.LINEAR_WEBHOOK_SECRET:
            response["warning"] = "LINEAR_WEBHOOK_SECRET is not configured. Webhook signature verification is disabled."
        return response

    # ── disconnect ────────────────────────────────────────────────────

    async def disconnect(self, org_id: int) -> None:
        row = self._get_plugin_config(org_id)
        if row:
            access_token = row.access_token or ""
            pd = row.provider_data or {}
            auth_mode = pd.get("auth_mode", "user")

            # Delete per-org webhook only for legacy user-mode rows
            webhook_id = pd.get("webhook_id", "")
            if webhook_id and access_token and auth_mode not in ("app", "api_key"):
                try:
                    api = _LinearApiClient(access_token)
                    await api.delete_webhook(webhook_id)
                except Exception:
                    logger.warning("linear.webhook_delete_failed", extra={"org_id": org_id})

            # Revoke OAuth tokens; API keys cannot be revoked via API
            if access_token and auth_mode != "api_key":
                try:
                    await _revoke_token(access_token)
                except Exception:
                    pass

        self.persist_disconnection(org_id)
        logger.info("linear.disconnected", extra={"org_id": org_id})

    # ── API key resolver ──────────────────────────────────────────────

    def _get_api_key(self, org_id: int) -> str:
        """Return the effective API token for Linear calls.

        On-prem: loads from BYO secret config (stored by _connect_api_key).
        Cloud:   uses the stored OAuth access_token from the DB row.
        """
        if get_settings().is_on_prem:
            byo = self._load_secret_config(org_id)
            key = byo.get("api_key")
            if not key:
                # Backward compat: fall back to access_token column
                row = self._get_plugin_config(org_id)
                if row and row.access_token:
                    return row.access_token
                raise ValueError(f"No API key configured for org {org_id}")
            return key
        token = self.get_stored_token(org_id)
        if not token:
            raise ValueError(f"No access token for org {org_id}")
        return token

    # ── test_connection ───────────────────────────────────────────────

    async def test_connection(self, org_id: int) -> dict:
        import datetime

        checked_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        try:
            if get_settings().is_on_prem:
                byo = self._load_secret_config(org_id)
                api_key = byo.get("api_key")
                if not api_key:
                    return {"ok": False, "checked_at": checked_at, "details": "No API key configured"}
                async with httpx.AsyncClient() as client:
                    resp = await client.post(
                        LINEAR_GRAPHQL,
                        json={"query": "{ viewer { id name email } }"},
                        headers={"Authorization": api_key, "Content-Type": "application/json"},
                        timeout=10,
                    )
                data = resp.json()
                if "errors" in data:
                    return {"ok": False, "checked_at": checked_at, "details": data["errors"][0].get("message")}
                viewer = data["data"]["viewer"]
                label = viewer.get("email") or viewer.get("name", "")
                return {"ok": True, "checked_at": checked_at, "details": f"Connected as {label}"}
            else:
                result = await self.health_check(org_id)
                return {
                    "ok": result.get("healthy", False),
                    "checked_at": checked_at,
                    "details": result.get("status", result.get("reason", "")),
                }
        except Exception as exc:
            return {"ok": False, "checked_at": checked_at, "details": str(exc)}

    # ── get_setup_assets ──────────────────────────────────────────────

    async def get_setup_assets(self, org_id: int, params: dict) -> dict:
        settings = get_settings()
        if not settings.is_on_prem:
            return {}
        webhook_url = f"{settings.BACKEND_URL}/v1/plugins/linear/webhooks/{org_id}"
        return {
            "webhook_url": webhook_url,
            "create_api_key_url": "https://linear.app/settings/api",
            "instructions": [
                "Create a dedicated service account in Linear",
                "Go to Settings \u2192 API \u2192 Personal API keys",
                "Generate a new API key and paste it above",
            ],
        }

    # ── health check ──────────────────────────────────────────────────

    async def health_check(self, org_id: int) -> dict:
        row = self._get_plugin_config(org_id)
        if not row or row.status != "connected":
            return {"healthy": False, "reason": "not_connected"}

        pd = row.provider_data or {}
        auth_mode = pd.get("auth_mode", "user")

        if auth_mode not in ("app", "api_key"):
            return {
                "healthy": False,
                "reason": "reconnect_required",
                "message": (
                    "This Linear connection uses legacy user OAuth. "
                    "Disconnect and reconnect as an org admin to upgrade "
                    "to app mode or API key mode."
                ),
            }

        try:
            api = _LinearApiClient(self._get_api_key(org_id))
            viewer = await api.get_viewer()
        except Exception as exc:
            return {"healthy": False, "reason": str(exc)}

        base = {
            "healthy": True,
            "auth_mode": auth_mode,
            "workspace": viewer.get("organization", {}).get("name"),
        }

        if auth_mode == "app":
            settings = get_settings()
            return {
                **base,
                "app_user_id": viewer.get("id"),
                "webhook_secret_configured": bool(settings.LINEAR_WEBHOOK_SECRET),
            }

        # api_key mode
        return {
            **base,
            "account_name": viewer.get("name"),
            "webhook_secret_configured": bool(pd.get("webhook_secret")),
            "webhook_mode": "manual",
        }

    # ── credential refresh ────────────────────────────────────────────

    async def refresh_credential(self, org_id: int, current: dict) -> Optional[dict]:
        """Refresh a Linear access token using the stored rotating refresh token.

        API key connections never expire and do not need refresh.
        """
        row = self._get_plugin_config(org_id)
        if row and (row.provider_data or {}).get("auth_mode") == "api_key":
            return None  # API keys do not expire; no refresh needed

        settings = get_settings()
        refresh_token = current.get("refresh_token")
        if not refresh_token:
            # Try fetching from DB row
            row = self._get_plugin_config(org_id)
            if row:
                refresh_token = row.refresh_token
        if not refresh_token:
            logger.warning("linear.refresh_credential: no refresh token for org_id=%s", org_id)
            return None

        async with httpx.AsyncClient(timeout=20) as client:
            try:
                r = await client.post(
                    LINEAR_TOKEN_URL,
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": refresh_token,
                        "client_id": settings.LINEAR_CLIENT_ID,
                        "client_secret": settings.LINEAR_CLIENT_SECRET,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                r.raise_for_status()
                data = r.json()
            except Exception as exc:
                logger.warning("linear.refresh_credential failed for org_id=%s: %s", org_id, exc)
                return None

        new_access = data.get("access_token")
        new_refresh = data.get("refresh_token")
        if not new_access:
            return None

        # Persist rotated tokens immediately
        from datetime import datetime, timedelta, timezone

        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        expires_in = data.get("expires_in", 86400)
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, self.plugin_id)
            if row:
                row.access_token = new_access
                if new_refresh:
                    row.refresh_token = new_refresh
                row.credential_expires_at = expires_at
                session.commit()

        logger.info("linear.refresh_credential: tokens rotated for org_id=%s", org_id)
        return {
            "access_token": new_access,
            "refresh_token": new_refresh or refresh_token,
        }

    # ── webhook handling ──────────────────────────────────────────────

    def verify_webhook_signature(self, body: bytes, headers: dict) -> tuple[bool, str]:
        """Verify HMAC-SHA256 signature for app-mode webhooks.

        Uses LINEAR_WEBHOOK_SECRET (app-level) from env. If the secret is not
        configured (dev mode), skip verification and return True with a warning.
        """
        sig_header = headers.get("linear-signature", "")
        if not sig_header:
            return False, "missing_signature"

        settings = get_settings()
        secret = settings.LINEAR_WEBHOOK_SECRET
        if not secret:
            logger.warning(
                "linear.verify_webhook_signature: LINEAR_WEBHOOK_SECRET not set; "
                "skipping signature verification (configure in production)"
            )
            return True, "no_secret_dev_mode"

        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig_header):
            return False, "invalid_signature"
        return True, "ok"

    def verify_webhook_signature_for_org(self, org_id: int, body: bytes, headers: dict) -> bool:
        """Full HMAC verification.

        - OAuth App mode: uses global ``LINEAR_WEBHOOK_SECRET`` from env.
        - API Key mode:   uses per-org ``webhook_secret`` stored in provider_data.
        - Legacy mode:    falls back to per-org ``webhook_secret``.
        """
        row = self._get_plugin_config(org_id)
        if not row:
            return False

        pd = row.provider_data or {}
        settings = get_settings()

        auth_mode = pd.get("auth_mode", "user")
        if auth_mode == "app" or pd.get("webhook_mode") == "oauth_app":
            # OAuth App mode: global secret configured on the Linear OAuth app
            secret = settings.LINEAR_WEBHOOK_SECRET
        else:
            # API key or legacy mode: per-org secret from provider_data
            secret = pd.get("webhook_secret", "")

        if not secret:
            return True  # Dev mode — no secret configured

        sig = headers.get("linear-signature", "")
        if not sig:
            return False
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)

    def resolve_org_id(self, payload: dict, headers: dict) -> Optional[int]:
        """Resolve org_id from Linear webhook payload using workspace_id mapping.

        App-mode webhooks arrive at a single URL without ?org_id=. We match
        payload.organizationId to provider_data.workspace_id in the DB.
        """
        org_linear_id = payload.get("organizationId")
        if not org_linear_id:
            return None

        try:
            from database.db import get_db_session
            from database.repositories.plugin_repo import PluginConfigRepository

            with get_db_session() as session:
                repo = PluginConfigRepository(session)
                rows = repo.list_connected(self.plugin_id)
                for row in rows:
                    pd = row.provider_data or {}
                    if pd.get("workspace_id") == org_linear_id:
                        return row.org_id
        except Exception as exc:
            logger.warning(
                "linear.resolve_org_id: DB lookup failed for organizationId=%s: %s",
                org_linear_id,
                exc,
            )
        return None

    def is_global_webhook_event(self, payload: dict) -> bool:
        """OAuthApp revoked events do not carry an org_id — handle globally."""
        return payload.get("type") == "OAuthApp" and payload.get("action") == "revoked"

    async def handle_webhook(self, org_id: Optional[int], payload: dict, headers: dict) -> dict:
        resource_type = payload.get("type", "")
        action = payload.get("action", "")

        # Replay guard
        if not _validate_webhook_timestamp(payload):
            logger.warning(
                "linear.handle_webhook: rejected stale payload type=%s action=%s",
                resource_type,
                action,
            )
            return {"_skip_persist": True, "status": "rejected_stale_timestamp"}

        # OAuthApp revoked: disconnect the org and skip persistence
        if resource_type == "OAuthApp" and action == "revoked":
            if org_id:
                try:
                    self.persist_disconnection(org_id)
                    logger.info("linear.handle_webhook: OAuthApp revoked — disconnected org_id=%s", org_id)
                except Exception as exc:
                    logger.warning(
                        "linear.handle_webhook: failed to disconnect org_id=%s on revoke: %s",
                        org_id,
                        exc,
                    )
            return {"_skip_persist": True, "status": "oauth_revoked"}

        # AgentSessionEvent
        if resource_type == "AgentSessionEvent":
            category = "agent_session"
            event_type = action  # "created" or "prompted"
            agent_session = payload.get("agentSession") or {}
            agent_activity = payload.get("agentActivity") or {}
            issue = agent_session.get("issue") or {}
            return {
                "category": category,
                "event_type": event_type,
                "source": "linear",
                "external_id": agent_session.get("id", ""),
                "metadata": {
                    "linear_type": resource_type,
                    "linear_action": action,
                    "agent_session_id": agent_session.get("id"),
                    "issue_id": issue.get("id"),
                    "issue_identifier": issue.get("identifier"),
                    # prompt_context is long — only include truncated hint; full data in Celery task
                    "has_prompt_context": bool(payload.get("promptContext")),
                    "agent_activity_id": agent_activity.get("id"),
                    "organization_id": payload.get("organizationId"),
                },
            }

        # Standard data-change events
        type_map = _EVENT_MAP.get(resource_type, {})
        if type_map:
            result = type_map.get(action)
            if result:
                category, event_type = result
            else:
                category, event_type = "unknown", f"{resource_type}.{action}"
        else:
            category, event_type = "unknown", f"{resource_type}.{action}"

        data = payload.get("data", {})
        external_id = data.get("id") or data.get("identifier") or ""

        if resource_type == "Issue":
            _emit_linear_issue_to_brain(org_id, payload, data, action)
        elif resource_type == "Document":
            _emit_linear_document_to_brain(org_id, payload, data, action)

        return {
            "category": category,
            "event_type": event_type,
            "source": "linear",
            "external_id": str(external_id),
            "metadata": {
                "linear_type": resource_type,
                "linear_action": action,
                "identifier": data.get("identifier"),
                "title": data.get("title"),
                "team_id": data.get("team", {}).get("id") if isinstance(data.get("team"), dict) else None,
                "url": data.get("url"),
                "organization_id": payload.get("organizationId"),
            },
        }

    async def emit_agent_activity(
        self,
        org_id: int,
        session_id: str,
        content: dict,
    ) -> bool:
        """Emit an AgentActivity to a Linear agent session.

        content must be one of the Linear activity types:
          {"type": "thought", "body": "..."}
          {"type": "response", "body": "..."}
          {"type": "action", "action": "...", "parameter": "...", "result": "..."}
          {"type": "elicitation", "body": "..."}
          {"type": "error", "body": "..."}

        Returns True on success.
        """
        await self.ensure_credential_valid(org_id)
        row = self._get_plugin_config(org_id)
        if not row:
            return False
        try:
            api_key = self._get_api_key(org_id)
        except ValueError:
            return False

        mutation = """
mutation AgentActivityCreate($input: AgentActivityCreateInput!) {
  agentActivityCreate(input: $input) {
    success
    agentActivity { id }
  }
}
"""
        api = _LinearApiClient(api_key)
        try:
            data = await api._execute(
                mutation,
                {
                    "input": {
                        "agentSessionId": session_id,
                        "content": content,
                    }
                },
            )
            result = data.get("agentActivityCreate", {})
            if not result.get("success"):
                logger.warning("linear.emit_agent_activity: success=false for session_id=%s", session_id)
                return False
            return True
        except Exception as exc:
            logger.warning("linear.emit_agent_activity failed for session_id=%s: %s", session_id, exc)
            return False

    # ── BaseTicketPlugin methods ──────────────────────────────────────

    async def list_projects(self, org_id: int) -> List[Dict[str, Any]]:
        """Returns Linear teams as 'projects'."""
        row = self._get_plugin_config(org_id)
        if not row:
            return []
        await self.ensure_credential_valid(org_id)
        api = _LinearApiClient(self._get_api_key(org_id))
        teams = await api.list_teams()
        return [{"id": t["id"], "key": t["key"], "name": t["name"]} for t in teams]

    async def create_ticket(self, org_id: int, project_key: str, summary: str, **kwargs: Any) -> dict:
        """Create a Linear issue. project_key is treated as team key or team ID."""
        row = self._get_plugin_config(org_id)
        if not row:
            raise RuntimeError("Linear not connected for this org")
        await self.ensure_credential_valid(org_id)
        api = _LinearApiClient(self._get_api_key(org_id))

        # Resolve team_id from key
        teams = await api.list_teams()
        team = next(
            (t for t in teams if t["key"] == project_key or t["id"] == project_key),
            teams[0] if teams else None,
        )
        if not team:
            raise ValueError(f"Linear team '{project_key}' not found")

        inp: dict = {"teamId": team["id"], "title": summary}
        if kwargs.get("description"):
            inp["description"] = kwargs["description"]
        if kwargs.get("priority") is not None:
            inp["priority"] = kwargs["priority"]
        if kwargs.get("assignee_id"):
            inp["assigneeId"] = kwargs["assignee_id"]
        if kwargs.get("label_ids"):
            inp["labelIds"] = kwargs["label_ids"]
        if kwargs.get("state_id"):
            inp["stateId"] = kwargs["state_id"]

        # Branding for app-actor mode: show actions as "CognitivTrust"
        if (row.provider_data or {}).get("auth_mode") == "app":
            inp["createAsUser"] = "CognitivTrust"

        data = await api._execute(_CREATE_ISSUE_MUTATION, {"input": inp})
        result = data.get("issueCreate", {})
        if not result.get("success"):
            raise RuntimeError("Linear issueCreate returned success=false")
        issue = result.get("issue", {})
        await _emit_linear_issue_to_brain_async(org_id, issue, "create")
        return issue

    async def list_cycles(self, org_id: int, team_id: str) -> list:
        row = self._get_plugin_config(org_id)
        if not row:
            return []
        await self.ensure_credential_valid(org_id)
        api = _LinearApiClient(self._get_api_key(org_id))
        return await api.list_cycles(team_id)

    async def list_states(self, org_id: int, team_id: str) -> list:
        row = self._get_plugin_config(org_id)
        if not row:
            return []
        await self.ensure_credential_valid(org_id)
        api = _LinearApiClient(self._get_api_key(org_id))
        return await api.list_states(team_id)

    async def search_issues(self, org_id: int, filter_: Optional[dict] = None) -> list:
        row = self._get_plugin_config(org_id)
        if not row:
            return []
        await self.ensure_credential_valid(org_id)
        api = _LinearApiClient(self._get_api_key(org_id))
        return await api.list_issues(filter_)


plugin = LinearPlugin()
