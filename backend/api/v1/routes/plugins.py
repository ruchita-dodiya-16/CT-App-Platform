"""Unified plugin API — the single integration surface.

All plugin interactions go through ``/v1/plugins/{plugin_id}/...``
regardless of provider type (VCS, Chat, Ticket, IDE, Deployment, …).

The plugin registry resolves the correct implementation at runtime.
Category-specific sub-routes (VCS repos/branches, IDE setup/poll/
heartbeat/hooks) dispatch to the appropriate base class interface,
so adding a new IDE or VCS plugin requires zero router changes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel
from starlette.requests import ClientDisconnect

from database.db import get_db_session
from database.models.integration_models import WebhookEvent
from database.repositories.plugin_repo import PluginConfigRepository
from plugins.categories import CATEGORY_META, PluginCapability
from plugins.registry import PluginRegistry
from services.rbac import (
    get_current_user,
    require_org_permission,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/plugins", tags=["Plugins"])

_GITHUB_REPO_PART_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class ConnectRequest(BaseModel):
    config: Optional[dict] = None


class SendNotificationRequest(BaseModel):
    text: str
    channel: Optional[str] = None
    blocks: Optional[list] = None


class UpdateChatConfigRequest(BaseModel):
    notification_channel: Optional[str] = None


# ── Helpers ──────────────────────────────────────────────────────────


def _get_plugin_or_404(plugin_id: str):
    p = PluginRegistry.get(plugin_id)
    if not p:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")
    return p


def _require_org(user: dict) -> int:
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")
    return org_id


def _require_ide(plugin_id: str):
    from plugins.ide.base_ide import BaseIDEPlugin

    p = _get_plugin_or_404(plugin_id)
    if not isinstance(p, BaseIDEPlugin):
        raise HTTPException(status_code=400, detail=f"Plugin '{plugin_id}' is not an IDE plugin")
    return p


def _require_vcs(plugin_id: str):
    from plugins.version_control.base_vcs import BaseVCSPlugin

    p = _get_plugin_or_404(plugin_id)
    if not isinstance(p, BaseVCSPlugin):
        raise HTTPException(status_code=400, detail=f"Plugin '{plugin_id}' is not a VCS plugin")
    return p


async def _require_vcs_token(p, org_id: int, repo_full_name: str | None = None) -> str:
    """Return a valid access token for the VCS plugin.

    For ``APP_INSTALL`` plugins (e.g. GitHub App) tokens are generated
    on-demand via JWT exchange — there is no stored token in the DB. When
    *repo_full_name* is supplied the token is scoped to the installation that
    covers that repo, which is required when the App is installed on multiple
    orgs (otherwise the first installation is used and unrelated repos 404).
    For OAuth plugins the token is read directly from ``plugin_configs``.

    Raises 503 (not 401) so that the frontend's global auth interceptor
    does NOT treat a missing/expired VCS credential as an expired *platform*
    session and redirect the user to login.
    """
    if p.supports(PluginCapability.APP_INSTALL):
        cred = await p.ensure_credential_valid(org_id, repo_full_name=repo_full_name)
        if not cred.valid:
            raise HTTPException(
                status_code=503,
                detail=f"VCS integration unavailable: {cred.error}. Ensure the GitHub App is installed and connected.",
            )
        return cred.access_token
    token = p.get_stored_token(org_id)
    if not token:
        raise HTTPException(
            status_code=503,
            detail=f"VCS integration not connected: no credential found for {p.plugin_id}. "
            "Connect the integration from Settings → Integrations.",
        )
    return token


def _check(status: str, check_id: str, label: str, message: str, meta: Optional[dict] = None) -> dict:
    return {
        "id": check_id,
        "label": label,
        "status": status,
        "message": message,
        "meta": meta or {},
    }


def _summarize_checks(checks: list[dict]) -> dict:
    summary = {"pass": 0, "warn": 0, "fail": 0, "info": 0, "skipped": 0}
    for c in checks:
        key = c.get("status", "info")
        if key not in summary:
            key = "info"
        summary[key] += 1
    summary["total"] = len(checks)
    summary["ok"] = summary["fail"] == 0
    return summary


def _parse_repo_data(repo_data: Optional[str]) -> dict:
    if not repo_data:
        return {}
    try:
        repository = json.loads(repo_data)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="repo_data must be valid JSON") from exc
    if not isinstance(repository, dict):
        raise HTTPException(status_code=400, detail="repo_data must be a JSON object")
    return repository


def _validate_github_repo_data(repository: dict) -> tuple[dict, str, str, str]:
    """Return normalized GitHub repo data and validated owner/name/full_name."""
    if not repository:
        raise HTTPException(status_code=400, detail="repo_data is required for GitHub branch listing")

    full_name = repository.get("full_name")
    owner = repository.get("owner")
    name = repository.get("name")

    if isinstance(owner, dict):
        owner = owner.get("login")

    if isinstance(full_name, str) and full_name.strip():
        parts = full_name.strip().split("/")
        if len(parts) != 2:
            raise HTTPException(status_code=400, detail="repo_data.full_name must use the format 'owner/repo'")
        owner, name = parts

    if not isinstance(owner, str) or not isinstance(name, str):
        raise HTTPException(status_code=400, detail="repo_data must include repository owner and name")

    owner = owner.strip()
    name = name.strip()
    for label, value in (("owner", owner), ("name", name)):
        if value in {"", ".", ".."} or not _GITHUB_REPO_PART_RE.fullmatch(value):
            raise HTTPException(status_code=400, detail=f"Invalid GitHub repository {label}")

    normalized = {**repository, "owner": owner, "name": name, "full_name": f"{owner}/{name}"}
    return normalized, owner, name, normalized["full_name"]


async def _run_plugin_checklist(plugin_id: str, p, org_id: int) -> dict:
    """Run integration diagnostics for a plugin and return checklist items."""
    from database.repositories.document_repo import WebhookSubscriptionRepository
    from plugins.chat.base_chat import BaseChatPlugin
    from plugins.ide.base_ide import BaseIDEPlugin
    from plugins.ticket_orchestration.base_ticket import BaseTicketPlugin
    from plugins.version_control.base_vcs import BaseVCSPlugin

    checks: list[dict] = []
    conn = p.get_connection_status(org_id)
    connected = bool(conn.get("connected"))
    checks.append(
        _check(
            "pass" if connected else "fail",
            "connection",
            "Integration connected",
            "Plugin is connected to this organization." if connected else "Plugin is not connected.",
            {"status": conn.get("status")},
        )
    )

    if not connected:
        return {
            "plugin_id": plugin_id,
            "category": p.category.value,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "checks": checks,
            "summary": _summarize_checks(checks),
        }

    try:
        health = await p.health_check(org_id)
        healthy = bool(health.get("healthy", False))
        checks.append(
            _check(
                "pass" if healthy else "fail",
                "credential",
                "Credential validity",
                "Stored credential/token is valid." if healthy else health.get("error", "Credential check failed."),
                {"health": health},
            )
        )
    except Exception as exc:
        checks.append(
            _check(
                "fail",
                "credential",
                "Credential validity",
                f"Credential check raised error: {exc}",
            )
        )

    plugin_row = None
    with get_db_session() as session:
        repo = PluginConfigRepository(session)
        plugin_row = repo.get_for_org(org_id, plugin_id)

    if p.supports(PluginCapability.WEBHOOKS):
        pdata = (plugin_row.provider_data if plugin_row else {}) or {}

        from core.config import get_settings as _get_settings

        _use_app_install = p.supports(PluginCapability.APP_INSTALL) and not _get_settings().is_on_prem

        if _use_app_install:
            # App-based: single global webhook URL, no org_id needed
            endpoint = f"/v1/plugins/{plugin_id}/webhooks"
            checks.append(
                _check(
                    "info",
                    "webhook_endpoint",
                    "Webhook endpoint (App)",
                    "Configure this URL in the provider's App settings. All installations deliver events here.",
                    {"endpoint": endpoint},
                )
            )
            # Show connected App installations
            installations = pdata.get("installations", [])
            active = [i for i in installations if i.get("status") == "active"]
            checks.append(
                _check(
                    "pass" if active else "warn",
                    "app_installations",
                    "Connected App installations",
                    f"{len(active)} active installation(s) out of {len(installations)} total."
                    if installations
                    else "No App installations connected yet.",
                    {"active": len(active), "total": len(installations)},
                )
            )
        else:
            # PAT/on_prem (for APP_INSTALL plugins) or OAuth/token-based plugins:
            # use the per-org webhook URL.
            if p.supports(PluginCapability.APP_INSTALL) and _get_settings().is_on_prem:
                endpoint = f"/v1/plugins/{plugin_id}/webhooks?org_id={org_id}"
                wh_desc = (
                    "Register this URL as the webhook endpoint in each repository "
                    "you connect. GitHub will sign events with your per-org secret."
                )
            else:
                endpoint = f"/v1/plugins/{plugin_id}/webhooks?org_id={org_id}"
                wh_desc = "Use this endpoint to receive provider events."
            checks.append(
                _check(
                    "info",
                    "webhook_endpoint",
                    "Webhook endpoint",
                    wh_desc,
                    {"endpoint": endpoint},
                )
            )
            with get_db_session() as session:
                sub_repo = WebhookSubscriptionRepository(session)
                subs = sub_repo.list_for_plugin(org_id, plugin_id)
                checks.append(
                    _check(
                        "pass" if len(subs) > 0 else "warn",
                        "webhook_subscriptions",
                        "Webhook subscriptions",
                        f"{len(subs)} webhook subscription(s) configured."
                        if subs
                        else "No webhook subscriptions configured yet.",
                        {"count": len(subs)},
                    )
                )
            if plugin_id == "azure_devops":
                hooks = pdata.get("service_hooks", {}) or {}
                reg = len(hooks.get("registered", []) or [])
                failed = len(hooks.get("failed", []) or [])
                checks.append(
                    _check(
                        "pass" if reg > 0 and failed == 0 else ("warn" if reg > 0 else "fail"),
                        "provider_webhooks",
                        "Azure DevOps service hooks",
                        f"Registered {reg} service hook(s), {failed} failed.",
                        {"registered": reg, "failed": failed},
                    )
                )

    if isinstance(p, BaseVCSPlugin):
        # APP_INSTALL plugins generate tokens on-demand; no stored token in DB
        if p.supports(PluginCapability.APP_INSTALL):
            try:
                cred = await p.ensure_credential_valid(org_id)
                if not cred.valid:
                    checks.append(
                        _check(
                            "fail",
                            "vcs_token",
                            "Token generation",
                            f"Failed to obtain installation token: {cred.error}",
                        )
                    )
                else:
                    token = cred.access_token
                    try:
                        repos = await p.list_repositories(token, {})
                        checks.append(
                            _check(
                                "pass" if repos else "warn",
                                "vcs_repos",
                                "Repository access",
                                f"Fetched {len(repos)} repository(ies).",
                                {"count": len(repos)},
                            )
                        )
                    except Exception as exc:
                        checks.append(_check("fail", "vcs_repos", "Repository access", f"Repo listing failed: {exc}"))
            except Exception as exc:
                checks.append(_check("fail", "vcs_token", "Token generation", f"Token check raised error: {exc}"))
        else:
            token = p.get_stored_token(org_id)
            if not token:
                checks.append(_check("fail", "vcs_token", "Stored VCS token", "No stored token found."))
            else:
                try:
                    repos = await p.list_repositories(token, {})
                    checks.append(
                        _check(
                            "pass" if len(repos) > 0 else "warn",
                            "vcs_repos",
                            "Repository access",
                            f"Fetched {len(repos)} repository(ies).",
                            {"count": len(repos)},
                        )
                    )
                    if repos:
                        try:
                            branches = await p.list_branches(token, repos[0])
                            checks.append(
                                _check(
                                    "pass",
                                    "vcs_branches",
                                    "Branch access",
                                    f"Fetched {len(branches)} branch(es) for sample repo.",
                                    {"count": len(branches), "sample_repo": repos[0].get("name")},
                                )
                            )
                        except Exception as exc:
                            checks.append(
                                _check("warn", "vcs_branches", "Branch access", f"Branch check failed: {exc}")
                            )
                except Exception as exc:
                    checks.append(_check("fail", "vcs_repos", "Repository access", f"Repo listing failed: {exc}"))

    elif isinstance(p, BaseChatPlugin):
        try:
            channels = await p.list_channels(org_id)
            checks.append(
                _check(
                    "pass" if len(channels) > 0 else "warn",
                    "chat_channels",
                    "Channel access",
                    f"Fetched {len(channels)} chat channel(s).",
                    {"count": len(channels)},
                )
            )
        except Exception as exc:
            checks.append(_check("fail", "chat_channels", "Channel access", f"Channel listing failed: {exc}"))

        cfg = (plugin_row.config if plugin_row else {}) or {}
        notif = cfg.get("notification_channel")
        checks.append(
            _check(
                "pass" if notif else "warn",
                "chat_notification_channel",
                "Primary notification channel",
                f"Configured notification channel: {notif}" if notif else "Notification channel not configured.",
                {"notification_channel": notif},
            )
        )

    elif isinstance(p, BaseTicketPlugin):
        try:
            projects = await p.list_projects(org_id)
            checks.append(
                _check(
                    "pass" if len(projects) > 0 else "warn",
                    "ticket_projects",
                    "Ticket projects access",
                    f"Fetched {len(projects)} ticket project(s).",
                    {"count": len(projects)},
                )
            )
        except NotImplementedError:
            checks.append(
                _check(
                    "warn",
                    "ticket_projects",
                    "Ticket projects access",
                    "Project listing is not implemented for this ticket plugin yet.",
                )
            )
        except Exception as exc:
            checks.append(_check("fail", "ticket_projects", "Ticket projects access", f"Project listing failed: {exc}"))

    elif isinstance(p, BaseIDEPlugin):
        try:
            hooks = p.get_default_hook_config()
            checks.append(
                _check(
                    "pass" if hooks else "warn",
                    "ide_hooks",
                    "Hook configuration",
                    "Default IDE hook configuration is available." if hooks else "No hook configuration found.",
                    {"hooks": hooks},
                )
            )
        except Exception as exc:
            checks.append(_check("fail", "ide_hooks", "Hook configuration", f"Hook config check failed: {exc}"))
        try:
            sessions = BaseIDEPlugin.list_sessions(org_id, ide_type=plugin_id).get("sessions", [])
            checks.append(
                _check(
                    "info",
                    "ide_sessions",
                    "Active IDE sessions",
                    f"{len(sessions)} IDE session(s) found.",
                    {"count": len(sessions)},
                )
            )
        except Exception as exc:
            checks.append(_check("warn", "ide_sessions", "Active IDE sessions", f"Session query failed: {exc}"))

    return {
        "plugin_id": plugin_id,
        "category": p.category.value,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "checks": checks,
        "summary": _summarize_checks(checks),
    }


# ── List / Discover ──────────────────────────────────────────────────


_plug_read = Depends(require_org_permission("plugins", "read"))
_plug_connect = Depends(require_org_permission("plugins", "connect"))
_plug_disconnect = Depends(require_org_permission("plugins", "disconnect"))
_plug_admin = Depends(require_org_permission("plugins", "admin"))


@router.get("")
async def list_plugins(user: dict = Depends(get_current_user), _ctx=_plug_read):
    """List all registered plugins with metadata and per-org connection status."""
    plugins = [
        p for p in PluginRegistry.list_all() if not (getattr(p, "_manifest", None) and p._manifest.status == "internal")
    ]
    org_id = user.get("org_id")

    connection_map: dict = {}
    if org_id:
        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_all_for_org(org_id)
            for row in rows:
                connection_map[row.plugin_id] = {
                    "connected": row.status == "connected",
                    "status": row.status,
                    "integration_identifier": row.integration_identifier,
                    "connected_at": row.connected_at.isoformat() if row.connected_at else None,
                    "credential_status": row.credential_status,
                }

    result = []
    for p in plugins:
        meta = p.meta
        conn = connection_map.get(
            p.plugin_id,
            {
                "connected": False,
                "status": "not_configured",
                "integration_identifier": None,
                "connected_at": None,
                "credential_status": None,
            },
        )
        meta["connection"] = conn
        result.append(meta)

    categories = [{"key": k, **v} for k, v in sorted(CATEGORY_META.items(), key=lambda item: item[1]["order"])]

    return {"plugins": result, "count": len(result), "categories": categories}


# ══════════════════════════════════════════════════════════════════════
# Static-path routes MUST be above /{plugin_id} to avoid capture
# ══════════════════════════════════════════════════════════════════════


@router.get("/ide/all-hooks")
async def all_ide_hooks(user: dict = Depends(get_current_user)):
    """Return hook configs for all registered IDE plugins."""
    from plugins.ide.base_ide import BaseIDEPlugin

    result = {}
    for p in PluginRegistry.list_all():
        if isinstance(p, BaseIDEPlugin):
            result[p.plugin_id] = p.get_default_hook_config()
    return result


# ══════════════════════════════════════════════════════════════════════
# Dynamic /{plugin_id} routes
# ══════════════════════════════════════════════════════════════════════


@router.get("/{plugin_id}")
async def get_plugin(plugin_id: str, user: dict = Depends(get_current_user), _ctx=_plug_read):
    """Get a single plugin's metadata and connection status."""
    p = _get_plugin_or_404(plugin_id)
    meta = p.meta
    org_id = user.get("org_id")
    if org_id:
        meta["connection"] = p.get_connection_status(org_id)
    return meta


# ── Connect / Disconnect ─────────────────────────────────────────────


@router.post("/{plugin_id}/connect")
async def connect_plugin(
    plugin_id: str,
    req: ConnectRequest,
    user: dict = Depends(get_current_user),
    _ctx=_plug_connect,
):
    """Connect a plugin for the current organization."""
    from plugins.chat.base_chat import BaseChatPlugin
    from plugins.ticket_orchestration.base_ticket import BaseTicketPlugin

    p = _get_plugin_or_404(plugin_id)
    org_id = _require_org(user)

    if isinstance(p, BaseChatPlugin):
        from services.chat_integration_service import ChatIntegrationService

        limit_err = ChatIntegrationService.check_single_chat_limit(org_id, plugin_id)
        if limit_err:
            raise HTTPException(status_code=409, detail=limit_err)
    elif isinstance(p, BaseTicketPlugin):
        from services.ticket_integration_service import TicketIntegrationService

        limit_err = TicketIntegrationService.check_single_ticket_limit(org_id, plugin_id)
        if limit_err:
            raise HTTPException(status_code=409, detail=limit_err)

    config = req.config or {}
    # Validate installation_id when present.
    # GitHub App installations use positive integers; Forge installations use
    # string ARIs like "ari:cloud:ecosystem::installation/...".  Accept both.
    if "installation_id" in config:
        raw_id = config["installation_id"]
        if raw_id is None or raw_id == "":
            raise HTTPException(status_code=400, detail="installation_id must not be empty")
        # If it looks numeric, coerce to int and enforce positive.
        if isinstance(raw_id, (int, float)) or (isinstance(raw_id, str) and raw_id.lstrip("-").isdigit()):
            try:
                inst_id = int(raw_id)
                if inst_id <= 0:
                    raise ValueError("must be positive")
                config = {**config, "installation_id": inst_id}
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="installation_id must be a positive integer")
        # Otherwise keep as-is (string ARI for Forge, etc.)

    try:
        result = await p.connect(org_id, config, user=user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("error", "Connection failed"))

    # Run health check immediately after a completed connection so the UI
    # knows the credentials are valid, not just stored.
    _COMPLETE_STATUSES = {"connected", "reconnected"}
    _INCOMPLETE_STATUSES = {
        "redirect_required",
        "oauth_redirect",
        "requires_install",
        "pending",
        "heartbeat_ok",
        "no_org_id",
        "ignored",
        "uninstalled",
    }
    if result.get("status") in _COMPLETE_STATUSES or (
        result.get("status") not in _INCOMPLETE_STATUSES and result.get("status") is not None
    ):
        try:
            health = await p.health_check(org_id)
            result["verified"] = health.get("healthy", False)
            result["health_check"] = health
            if health.get("healthy"):
                p.update_credential_status(org_id, status="valid")
            else:
                reason = health.get("reason", "check_failed")
                p.update_credential_status(org_id, status="warning", error=reason)
        except Exception as _hc_exc:
            logger.warning(
                "post-connect health_check failed plugin_id=%s org_id=%s: %s",
                plugin_id,
                org_id,
                _hc_exc,
            )
            result["verified"] = False
            result["health_check"] = {"healthy": False, "reason": str(_hc_exc)}

    return {"ok": True, **result}


@router.delete("/{plugin_id}/disconnect")
async def disconnect_plugin(
    plugin_id: str,
    user: dict = Depends(get_current_user),
    _ctx=_plug_disconnect,
):
    """Disconnect a plugin.

    For App-install plugins (e.g. GitHub App) this is equivalent to clicking
    "Unlink" for every connected GitHub org: all installations are removed
    from the provider, the cascade (repos → inactive, PR runs → outdated,
    projects → inactive) fires, and the plugin is marked disconnected.

    For OAuth/token plugins the previous behaviour is preserved.
    """
    p = _get_plugin_or_404(plugin_id)
    org_id = _require_org(user)

    if p.supports(PluginCapability.APP_INSTALL):
        # Full cascade — same effect as manually unlinking every org installation.
        try:
            result = await p.disconnect(org_id, uninstall_from_provider=True)
        except TypeError:
            # Plugin does not yet accept extra kwargs — fall back gracefully.
            result = await p.disconnect(org_id)
        return {
            "ok": True,
            "plugin_id": plugin_id,
            "status": "disconnected",
            **(result if isinstance(result, dict) else {}),
        }

    await p.disconnect(org_id)
    return {"ok": True, "plugin_id": plugin_id, "status": "disconnected"}


# ── Integration OAuth endpoints ──────────────────────────────────────


async def _complete_plugin_oauth(
    plugin_id: str,
    org_id: int,
    code: str,
    callback_url: str,
    redirect_url: str,
) -> "RedirectResponse":
    """Core plugin OAuth completion logic.

    Called by the unified auth callback (``auth.py:oauth_callback``) when
    ``state.flow == "integration"``.

    Contains all plugin token-exchange and connection logic as a plain
    async function so it can be imported and tested independently.

    Parameters
    ----------
    plugin_id : str
        Plugin identifier (e.g. ``"github"``)
    org_id : int
        Organisation the plugin will be connected to
    code : str
        OAuth authorisation code from the IdP
    callback_url : str
        The redirect URI registered with the IdP (must match exactly)
    redirect_url : str
        Frontend URL to redirect to after completion
    """
    from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

    from core.config import get_settings

    def _append_params(base_url: str, params: dict) -> str:
        """Safely append query params to a URL that may already have some."""
        parsed = urlparse(base_url)
        existing = parse_qs(parsed.query)
        existing.update({k: [v] for k, v in params.items()})
        new_query = urlencode({k: v[0] for k, v in existing.items()})
        return urlunparse(parsed._replace(query=new_query))

    p = _get_plugin_or_404(plugin_id)
    settings = get_settings()

    try:
        if plugin_id == "github":
            token_data = await p.exchange_code(code, callback_url, settings.GH_CLIENT_ID, settings.GH_CLIENT_SECRET)
        elif plugin_id == "azure_devops":
            token_data = await p.exchange_code(code, callback_url, settings.ADO_CLIENT_ID, settings.ADO_CLIENT_SECRET)
        elif getattr(p, "exchange_oauth_code", None):
            import inspect as _inspect

            _sig = _inspect.signature(p.exchange_oauth_code)
            if "org_id" in _sig.parameters:
                token_data = await p.exchange_oauth_code(code, callback_url, org_id=org_id)
            else:
                token_data = await p.exchange_oauth_code(code, callback_url)
        else:
            logger.error(
                "Plugin %s does not implement exchange_oauth_code; cannot complete OAuth flow",
                plugin_id,
            )
            return RedirectResponse(
                url=_append_params(redirect_url, {"error": "oauth_not_supported"}),
                status_code=302,
            )

        logger.info(
            "Plugin OAuth token exchange succeeded for %s: has_access_token=%s, has_refresh=%s, scope=%s",
            plugin_id,
            bool(token_data.get("access_token")),
            bool(token_data.get("refresh_token")),
            (token_data.get("scope") or "")[:80],
        )

        access_token = token_data.get("access_token")
        if not access_token:
            logger.error("Plugin OAuth callback: no access_token in response for %s", plugin_id)
            return RedirectResponse(
                url=_append_params(redirect_url, {"error": "no_token"}),
                status_code=302,
            )

        config = {
            "access_token": access_token,
            "refresh_token": token_data.get("refresh_token"),
            "scopes": token_data.get("scope"),
        }

        # Some plugins (like Slack) carry extra fields directly in token_data.
        if plugin_id == "slack":
            for k, v in token_data.items():
                config[k] = v

        result = await p.connect(org_id, config)
        logger.info("Plugin connect result for %s (org=%s): %s", plugin_id, org_id, result)

        if isinstance(result, dict) and result.get("status") == "error":
            logger.error("Plugin connect returned error for %s: %s", plugin_id, result.get("error"))
            return RedirectResponse(
                url=_append_params(redirect_url, {"error": "connect_failed", "detail": result.get("error", "")[:100]}),
                status_code=302,
            )

        redirect_params = {"connected": plugin_id}
        if isinstance(result, dict) and result.get("warning"):
            redirect_params["warning"] = result["warning"][:200]

        return RedirectResponse(
            url=_append_params(redirect_url, redirect_params),
            status_code=302,
        )

    except Exception:
        logger.exception("Plugin OAuth completion failed for %s", plugin_id)
        return RedirectResponse(
            url=_append_params(redirect_url, {"error": "connection_failed"}),
            status_code=302,
        )


@router.get("/{plugin_id}/app/install")
async def plugin_app_install(
    plugin_id: str,
    request: Request,
):
    """Initiate an App-based installation flow for any ``APP_INSTALL`` plugin.

    **No authentication required** — this route simply redirects the browser to
    the provider's public App install page (e.g.
    ``https://github.com/apps/{slug}/installations/new``).  Requiring a Bearer
    token would break the flow because the browser navigates directly to this
    URL and cannot attach an ``Authorization`` header.

    The provider redirects back to ``GET /v1/plugins/{plugin_id}/app/setup``
    after the user approves the installation.
    """
    p = _get_plugin_or_404(plugin_id)
    if not p.supports(PluginCapability.APP_INSTALL):
        raise HTTPException(
            status_code=400,
            detail=f"Plugin '{plugin_id}' does not support App-based installation.",
        )
    try:
        install_url = p.get_app_install_url()
    except NotImplementedError:
        raise HTTPException(status_code=500, detail="App install URL not implemented for this plugin")
    except ValueError:
        raise HTTPException(
            status_code=503, detail="Integration configuration error. Please check the integration setup."
        )
    return RedirectResponse(url=install_url, status_code=302)


@router.get("/{plugin_id}/app/setup")
async def plugin_app_setup(
    plugin_id: str,
    request: Request,
    installation_id: Optional[int] = Query(None),
    setup_action: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
):
    """Post-installation redirect callback for any ``APP_INSTALL`` plugin.

    **No authentication required** — the provider (e.g. GitHub) redirects the
    browser here after installation and cannot attach a Bearer token.  The
    user's identity is resolved from the Starlette session cookie set at login.
    If no session is found the browser is sent to the login page with the
    ``installation_id`` preserved so the link can be completed after
    authentication.

    Two happy paths:
    1. **Webhook-driven** (automatic): the provider's ``installation.created``
       webhook already ran ``plugin.connect()`` — this call is idempotent.
    2. **Redirect-driven** (this route): explicit link via the
       ``installation_id`` query param returned by the provider.
    """
    from core.config import get_settings

    p = _get_plugin_or_404(plugin_id)
    if not p.supports(PluginCapability.APP_INSTALL):
        raise HTTPException(
            status_code=400,
            detail=f"Plugin '{plugin_id}' does not support App-based setup.",
        )

    settings = get_settings()
    frontend_url = settings.FRONTEND_URL.rstrip("/")
    integrations_path = "/settings/integrations"

    if not installation_id:
        return RedirectResponse(
            url=f"{frontend_url}{integrations_path}?error=missing_installation_id",
            status_code=302,
        )

    # The platform uses JWT Bearer tokens stored in the browser (not Starlette
    # session cookies), so org_id is NOT available server-side at this point —
    # the browser was redirected here by the provider without an Authorization
    # header.
    #
    # Strategy: redirect to the frontend SPA with the installation_id as a
    # query param.  The frontend is already authenticated (JWT in memory) and
    # will call POST /v1/plugins/{plugin_id}/connect to complete the link.
    logger.info(
        "App setup callback: plugin=%s installation_id=%s setup_action=%s — redirecting to frontend to complete link",
        plugin_id,
        installation_id,
        setup_action,
    )
    return RedirectResponse(
        url=(
            f"{frontend_url}{integrations_path}"
            f"?connected={plugin_id}"
            f"&installation_id={installation_id}"
            f"&plugin_id={plugin_id}"
        ),
        status_code=302,
    )


@router.get("/{plugin_id}/app/installations")
async def plugin_app_installations_list(
    plugin_id: str,
    user: dict = Depends(get_current_user),
):
    """List all provider App installations visible to this platform.

    Used as a **fallback linking flow** for ``APP_INSTALL`` plugins when the
    provider's Setup URL callback did not fire (e.g. local dev where the
    provider cannot reach ``localhost``).  The frontend shows the returned
    installations and lets the user link one explicitly via
    ``POST /v1/plugins/{plugin_id}/connect``.
    """
    p = _get_plugin_or_404(plugin_id)
    if not p.supports(PluginCapability.APP_INSTALL):
        raise HTTPException(
            status_code=400,
            detail=f"Plugin '{plugin_id}' does not support App-based installation.",
        )
    org_id = _require_org(user)
    try:
        installations = await p.list_app_installations(org_id)
    except NotImplementedError:
        raise HTTPException(status_code=500, detail="Listing installations is not supported by this integration")
    return {"plugin_id": plugin_id, "installations": installations}


@router.get("/{plugin_id}/installations")
async def plugin_installations_linked(
    plugin_id: str,
    user: dict = Depends(get_current_user),
    _ctx=_plug_read,
):
    """List App installations **linked to the current org** for this plugin.

    Reads from ``plugin_configs.provider_data.installations[]`` populated by
    :py:meth:`plugin.connect` / webhook lifecycle handlers.  Each entry is
    enriched with ``manage_url`` (deep link to the provider's per-install
    settings page) so the UI can offer a "Manage on GitHub" action.

    For non-``APP_INSTALL`` plugins this returns ``[]``.
    """
    p = _get_plugin_or_404(plugin_id)
    org_id = _require_org(user)

    installations: list[dict] = []
    with get_db_session() as session:
        repo = PluginConfigRepository(session)
        row = repo.get_for_org(org_id, plugin_id)
        # Only surface installations when the plugin is actively connected so
        # we don't leak historical rows left behind after a full disconnect.
        if row and row.status == "connected" and row.provider_data:
            installations = list(row.provider_data.get("installations") or [])

    for inst in installations:
        try:
            inst["manage_url"] = p.get_app_manage_url(inst)
        except Exception:
            inst["manage_url"] = None

    return {
        "plugin_id": plugin_id,
        "installations": installations,
        "total": len(installations),
    }


@router.delete("/{plugin_id}/installations/{installation_id:path}")
async def plugin_installation_unlink(
    plugin_id: str,
    installation_id: str,
    keep_on_provider: bool = Query(
        False,
        description=(
            "If true, keep the App installed on the provider and only remove "
            "the link from this platform.  Default is false — the App is "
            "actually uninstalled on the provider so re-install flows show a "
            "fresh install screen instead of 'already installed'."
        ),
    ),
    user: dict = Depends(get_current_user),
    _ctx=_plug_disconnect,
):
    """Unlink a single App installation from the current org.

    By default this **actually uninstalls the App on the provider**
    (``DELETE /app/installations/{id}`` on GitHub) in addition to removing
    the mapping from ``provider_data.installations[]``.  This mirrors user
    intent: "unlink from my platform" means "I no longer want you talking
    to this GitHub org", which also means the App should stop being
    installed there — otherwise the user can't cleanly re-install later
    (GitHub shows "already installed").

    Cascade (handled inside the plugin):
      * ``org_repositories`` rows owned by the installation → ``inactive``
      * Active ``pr_analysis_runs`` for those repos → ``outdated`` + Celery
        tasks revoked
      * Projects left with zero active repos → ``inactive``

    Set ``?keep_on_provider=true`` to skip the provider-side uninstall
    (rare — useful only when you want to preserve an external installation
    but detach it from this platform tenant).
    """
    p = _get_plugin_or_404(plugin_id)
    if not p.supports(PluginCapability.APP_INSTALL):
        raise HTTPException(
            status_code=400,
            detail=f"Plugin '{plugin_id}' does not support App installations.",
        )
    org_id = _require_org(user)

    # Forge apps cannot be uninstalled remotely — always keep on provider and
    # return the Atlassian admin URL so the UI can guide the user.
    from plugins.platform.atlassian_forge.plugin import AtlassianForgePlugin

    is_forge = isinstance(p, AtlassianForgePlugin)
    if is_forge:
        keep_on_provider = True

    try:
        result = await p.disconnect(
            org_id,
            installation_id=installation_id,
            uninstall_from_provider=not keep_on_provider,
        )
    except TypeError:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Plugin '{plugin_id}' disconnect() does not accept "
                "installation_id — implement per-installation disconnect."
            ),
        )
    # ``result`` may be None for plugins that haven't been migrated to the
    # summary-returning contract yet; preserve backwards-compat by falling
    # back to a minimal payload.
    if not isinstance(result, dict):
        result = {}
    return {
        "ok": True,
        "plugin_id": plugin_id,
        "installation_id": installation_id,
        "status": "unlinked",
        "uninstalled_from_provider": result.get("uninstalled_from_provider", False),
        "plugin_fully_disconnected": result.get("plugin_fully_disconnected", False),
        "repos_deactivated": result.get("repos_deactivated", 0),
        "runs_outdated": result.get("runs_outdated", 0),
        "projects_deactivated": result.get("projects_deactivated", 0),
        # Forge-specific: URL where the admin can uninstall the app on Atlassian
        "atlassian_uninstall_url": result.get("atlassian_uninstall_url"),
        "provider_uninstall_note": result.get("note"),
    }


@router.get("/{plugin_id}/oauth/install")
async def plugin_oauth_install(
    plugin_id: str,
    request: Request,
    org_id: int = Query(...),
    redirect_uri: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Initiate OAuth flow for connecting a plugin to an organisation.

    For GitHub, this redirects to the GitHub App install page (not OAuth).
    For all other plugins, builds a signed state JWT and redirects to the
    provider OAuth authorise URL.

    Plugins with ``admin_required: true`` in their manifest are restricted to
    org owners and admins.
    """
    import os

    from core.config import get_settings
    from core.oauth_state import encode_oauth_state

    p = _get_plugin_or_404(plugin_id)

    # Enforce org-admin RBAC for admin_required plugins (manifest-driven).
    manifest = getattr(p, "_manifest", None)
    if manifest and getattr(manifest, "admin_required", False):
        user_role = user.get("org_role", "member")
        if user_role not in ("owner", "admin"):
            raise HTTPException(
                status_code=403,
                detail=("Only org admins can connect this integration. Ask an org owner or admin to complete setup."),
            )

    # App-based plugins: delegate to the generic app/install endpoint logic
    if p.supports(PluginCapability.APP_INSTALL):
        try:
            install_url = p.get_app_install_url()
        except (NotImplementedError, ValueError):
            raise HTTPException(
                status_code=503, detail="Integration configuration error. Please check the integration setup."
            )
        return {"url": install_url}

    if not p.supports(PluginCapability.OAUTH):
        raise HTTPException(status_code=400, detail=f"Plugin '{plugin_id}' does not support OAuth")

    settings = get_settings()
    api_base = (os.getenv("API_BASE_URL") or os.getenv("API_BASE") or "http://localhost/api").rstrip("/")

    callback_url = f"{api_base}/v1/auth/oauth/{plugin_id}/callback"

    frontend_url = os.getenv("FRONTEND_URL", "http://localhost:8080").rstrip("/")
    resolved_redirect = redirect_uri or f"{frontend_url}/settings/integrations"

    state_token = encode_oauth_state(
        flow="integration",
        provider=plugin_id,
        redirect_uri=resolved_redirect,
        org_id=org_id,
        plugin_id=plugin_id,
    )

    if plugin_id == "azure_devops":
        auth_url = p.get_authorize_url(settings.ADO_CLIENT_ID, callback_url, state_token)
    elif getattr(p, "get_oauth_install_url", None):
        import inspect as _inspect

        _sig = _inspect.signature(p.get_oauth_install_url)
        if "org_id" in _sig.parameters:
            auth_url = p.get_oauth_install_url(callback_url, state_token, org_id=org_id)
        else:
            auth_url = p.get_oauth_install_url(callback_url, state_token)
    elif getattr(p, "get_authorize_url", None):
        auth_url = p.get_authorize_url(callback_url, state_token)
    else:
        raise HTTPException(status_code=500, detail="OAuth method not implemented on plugin")

    # Return the provider authorize URL as JSON so the frontend can fetch it
    # with its Bearer token and then navigate the browser. A browser-direct
    # redirect (302) cannot carry the Authorization header so it would always
    # return 401 "Not authenticated".
    return {"url": auth_url}


# ── Health / Test ─────────────────────────────────────────────────────


@router.post("/{plugin_id}/test")
async def test_plugin(plugin_id: str, user: dict = Depends(get_current_user), _ctx=_plug_read):
    """Health-check a connected plugin."""
    p = _get_plugin_or_404(plugin_id)
    org_id = _require_org(user)
    result = await p.health_check(org_id)
    return {"ok": result.get("healthy", False), **result}


@router.get("/{plugin_id}/checklist")
async def plugin_checklist(
    plugin_id: str,
    user: dict = Depends(get_current_user),
    _ctx=_plug_read,
):
    """Run provider-specific integration diagnostics and return checklist."""
    p = _get_plugin_or_404(plugin_id)
    org_id = _require_org(user)
    return await _run_plugin_checklist(plugin_id, p, org_id)


# ── Webhooks ──────────────────────────────────────────────────────────


def _hash_payload(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _verify_webhook_signature(
    plugin_id: str,
    org_id: int,
    body: bytes,
    headers: dict,
) -> None:
    """Strict signature verification per plugin.

    For GitHub / Azure DevOps: reads a per-org ``webhook_secret`` from
    ``provider_data``.
    For Slack: uses ``SLACK_SIGNING_SECRET`` from settings (workspace-global).
    Falls through silently only when no secret is configured.
    """
    from core.security import (
        verify_azure_devops_webhook,
        verify_github_webhook,
    )

    if plugin_id == "slack":
        # Slack uses a global signing secret, not a per-org webhook_secret.
        from plugins.chat.slack.plugin import plugin as slack_plugin

        if not slack_plugin.verify_slack_signature(body, dict(headers)):
            raise HTTPException(
                status_code=401,
                detail="Invalid Slack signature",
            )
        return

    secret = _get_webhook_secret(plugin_id, org_id)
    if not secret:
        return

    if plugin_id == "github":
        sig = headers.get("x-hub-signature-256", "")
        if not sig:
            raise HTTPException(
                status_code=401,
                detail="Missing x-hub-signature-256 header",
            )
        if not verify_github_webhook(body, sig, secret):
            raise HTTPException(
                status_code=401,
                detail="Invalid GitHub signature",
            )
    elif plugin_id == "azure_devops":
        auth = headers.get("authorization", "")
        if not auth:
            raise HTTPException(
                status_code=401,
                detail="Missing Authorization header",
            )
        if not verify_azure_devops_webhook(body, auth, secret):
            raise HTTPException(
                status_code=401,
                detail="Invalid Azure DevOps auth",
            )
    else:
        # Generic: delegate to plugin's per-org verification if implemented
        p = PluginRegistry.get(plugin_id)
        if p and org_id is not None and hasattr(p, "verify_webhook_signature_for_org"):
            if not p.verify_webhook_signature_for_org(org_id, body, headers):
                raise HTTPException(
                    status_code=401,
                    detail=f"Invalid {plugin_id} webhook signature",
                )


def _get_webhook_secret(plugin_id: str, org_id: int) -> Optional[str]:
    """Retrieve the webhook secret from provider_data."""
    try:
        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, plugin_id)
            if row and row.provider_data:
                return row.provider_data.get("webhook_secret")
    except Exception:
        pass
    return None


def _dispatch_async_processing(
    plugin_id: str,
    event_id: int,
    contract_dict: dict,
) -> None:
    """Dispatch a single category-driven Celery task with the unified contract."""
    try:
        from celery_app import celery

        celery.send_task(
            "tasks.webhook_tasks.process_webhook_event",
            args=[event_id, contract_dict],
            queue="webhooks",
        )
        logger.info(
            "Dispatched process_webhook_event for %s event_id=%s category=%s",
            plugin_id,
            event_id,
            contract_dict.get("category", "?"),
        )
    except Exception as exc:
        logger.warning(
            "Celery dispatch failed for %s event %s: %s",
            plugin_id,
            event_id,
            exc,
        )


@router.post("/{plugin_id}/webhooks")
async def receive_webhook(
    plugin_id: str,
    request: Request,
    org_id: Optional[int] = Query(
        None,
        description="Organization ID for webhook routing (not needed for APP_INSTALL plugins)",
    ),
):
    """Inbound webhook receiver — works for every registered plugin.

    **APP_INSTALL plugins** (e.g. GitHub App):
    - A single URL receives events from *all* provider installations.
    - ``org_id`` query param is **not** required; the plugin resolves it from
      the payload via ``resolve_org_id()``.
    - Signature verification is **mandatory** and performed via
      ``plugin.verify_webhook_signature()`` using the App-level secret.
    - Installation lifecycle events (``installation``,
      ``installation_repositories``, ``installation_target``) are handled
      internally by the plugin and never persisted as ``WebhookEvent`` rows.

    **OAuth/token-based plugins** (Azure DevOps, Slack, etc.):
    - ``?org_id=`` query param is required (or derivable from the payload).
    - Signature verification uses the per-org secret stored in
      ``plugin_configs.provider_data.webhook_secret``.
    """
    p = _get_plugin_or_404(plugin_id)
    if not p.supports(PluginCapability.WEBHOOKS):
        raise HTTPException(
            status_code=400,
            detail=f"Plugin '{plugin_id}' does not support webhooks",
        )

    try:
        body = await request.body()
    except ClientDisconnect:
        # Sender (e.g. GitHub) closed the TCP connection before we could read
        # the body — this is a normal network condition, not a code error.
        # Return 200 so the sender does not retry immediately (CT-DEV-8S).
        logger.debug(
            "receive_webhook: client disconnected before body read plugin=%s",
            plugin_id,
        )
        return Response(status_code=200)
    # the ambiguity of dict(request.headers) which lowercases keys on some
    # ASGI servers but not others.
    headers = request.headers

    # ── APP_INSTALL: mandatory app-level signature check first ────────
    if p.supports(PluginCapability.APP_INSTALL):
        ok, reason = p.verify_webhook_signature(body, headers)
        if not ok:
            body_hash16 = hashlib.sha256(body).hexdigest()[:16]
            log_fn = logger.error if reason in ("secret_not_set", "not_configured") else logger.warning
            log_fn(
                "Webhook rejected plugin=%s reason=%s event=%s delivery=%s"
                " org_id_from_url=%s has_sig_header=%s body_hash16=%s",
                plugin_id,
                reason,
                headers.get("x-github-event", ""),
                headers.get("x-github-delivery", ""),
                org_id,
                bool(headers.get("x-hub-signature-256")),
                body_hash16,
            )
            raise HTTPException(status_code=401, detail="Invalid webhook signature")

    # ── Body parsing: branch on Content-Type ──────────────────────────
    # Slack sends slash commands as ``application/x-www-form-urlencoded``
    # and Events API as ``application/json``. The legacy code path only
    # handled JSON, which silently 400'd every slash command. We branch
    # here so a single ``/v1/plugins/{plugin}/webhooks`` URL works for
    # both — the plugin's ``handle_webhook`` sees a normalised dict
    # either way. Plan §J.8 / brain-context-contract §4.6.
    content_type = (headers.get("content-type") or "").lower()
    if "application/x-www-form-urlencoded" in content_type:
        from urllib.parse import parse_qs

        try:
            parsed_form = parse_qs(body.decode("utf-8"), keep_blank_values=True)
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="Invalid form-encoded payload")
        # parse_qs returns each value as a list; flatten the singletons
        # so the plugin sees the same shape as a JSON dict.
        payload = {k: (v[0] if len(v) == 1 else v) for k, v in parsed_form.items()}
        # Mark the payload so plugin code can branch without sniffing
        # Content-Type again (handy for slash commands vs events).
        payload.setdefault("_form_encoded", True)
    else:
        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(status_code=400, detail="Invalid JSON payload")

    # ── Resolve org_id from payload when not in query string ─────────
    if org_id is None:
        org_id = p.resolve_org_id(payload, headers)

    # ── Non-APP_INSTALL: org_id required + per-org secret check ──────
    if not p.supports(PluginCapability.APP_INSTALL):
        is_global_event = p.is_global_webhook_event(payload)
        if org_id is None and not is_global_event:
            raise HTTPException(
                status_code=400,
                detail="org_id query parameter is required or could not be resolved from payload",
            )
        if org_id is not None:
            _verify_webhook_signature(plugin_id, org_id, body, headers)

    result = await p.handle_webhook(org_id=org_id, payload=payload, headers=headers)

    if result.pop("_skip_persist", False):
        return JSONResponse(content=result)

    # Cannot persist or dispatch without a known org
    if org_id is None:
        installation_id = (payload.get("installation") or {}).get("id")
        logger.warning(
            "webhook event=%s plugin=%s unknown installation_id=%s — skipped",
            headers.get("x-github-event", ""),
            plugin_id,
            installation_id,
        )
        return JSONResponse(
            content={
                "status": "skipped",
                "reason": "unknown_installation",
                "event": headers.get("x-github-event", ""),
            }
        )

    category = result.get("category", "")
    event_type = result.get("event_type", "")
    external_id = result.get("external_id", "")
    metadata = result.get("metadata")

    payload_hash = _hash_payload(body)
    with get_db_session() as session:
        # Deduplicate: skip duplicate deliveries for the same payload within the hour
        dedup_window = datetime.now(timezone.utc) - timedelta(hours=1)
        duplicate = (
            session.query(WebhookEvent)
            .filter(
                WebhookEvent.org_id == org_id,
                WebhookEvent.payload_hash == payload_hash,
                WebhookEvent.created_at > dedup_window,
            )
            .first()
        )
        if duplicate:
            logger.info(
                "Duplicate webhook for org=%s plugin=%s event_id=%s — skipping",
                org_id,
                plugin_id,
                duplicate.id,
            )
            return {"status": "duplicate", "event_id": duplicate.id}

        event = WebhookEvent(
            org_id=org_id,
            source=plugin_id,
            category=category,
            event_type=event_type,
            external_id=external_id,
            metadata_payload=metadata,
            raw_payload=payload,
            payload_hash=payload_hash,
            status="received",
        )
        session.add(event)
        session.flush()
        event_id = event.id
        contract_dict = {
            "category": category,
            "event_type": event_type,
            "source": result.get("source", plugin_id),
            "external_id": external_id,
            "timestamp": result.get(
                "timestamp",
                datetime.now(timezone.utc).isoformat(),
            ),
            "metadata": metadata or {},
        }
        try:
            from services.brain_bridge.service import create_outbox_entry

            create_outbox_entry(
                session,
                webhook_event=event,
                contract_dict=contract_dict,
            )
        except Exception:
            logger.exception("Failed to enqueue backend-to-brain outbox event event_id=%s", event_id)
            raise

    _dispatch_async_processing(plugin_id, event_id, contract_dict)

    return {
        "status": result.get("status", "processed"),
        "event_id": event_id,
        "category": category,
        "event_type": event_type,
    }


# ══════════════════════════════════════════════════════════════════════
# IDE Plugin sub-routes — generic for any IDE (Cursor, Claude Code, …)
# ══════════════════════════════════════════════════════════════════════


class SetupCompleteBody(BaseModel):
    nonce: str


class HeartbeatBody(BaseModel):
    extension_version: str = "1.0.0"


@router.post("/{plugin_id}/setup/complete")
async def ide_setup_complete(
    plugin_id: str,
    body: SetupCompleteBody,
    user: dict = Depends(get_current_user),
):
    """Browser-side: bind a nonce to an API key for the IDE extension to poll."""
    p = _require_ide(plugin_id)
    return p.complete_setup(body.nonce, user)


@router.get("/{plugin_id}/setup/poll")
async def ide_setup_poll(
    plugin_id: str,
    nonce: str = Query(...),
):
    """Extension-side: poll for the API key. No auth — secured by nonce."""
    from plugins.ide.base_ide import BaseIDEPlugin

    p = _get_plugin_or_404(plugin_id)
    if not isinstance(p, BaseIDEPlugin):
        raise HTTPException(status_code=400, detail=f"Plugin '{plugin_id}' is not an IDE plugin")
    result = BaseIDEPlugin.poll_setup(nonce)
    if result.get("status") == "consumed":
        raise HTTPException(status_code=410, detail="Token already consumed")
    if result.get("status") == "expired":
        raise HTTPException(status_code=410, detail="Token expired")
    return result


@router.post("/{plugin_id}/token/refresh")
async def ide_token_refresh(
    plugin_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
):
    """Rotate the API key for an IDE session."""
    p = _require_ide(plugin_id)
    old_bearer = request.headers.get("authorization", "")
    return p.refresh_token(user, old_bearer)


@router.post("/{plugin_id}/heartbeat")
async def ide_heartbeat(
    plugin_id: str,
    body: HeartbeatBody,
    user: dict = Depends(get_current_user),
):
    """Record a heartbeat from an IDE extension."""
    p = _require_ide(plugin_id)
    return p.record_heartbeat(user, body.extension_version)


@router.post("/{plugin_id}/session/end")
async def ide_session_end(
    plugin_id: str,
    user: dict = Depends(get_current_user),
):
    """End an IDE session on logout / disconnect."""
    p = _require_ide(plugin_id)
    return p.end_session(user)


@router.get("/{plugin_id}/sessions")
async def ide_sessions(
    plugin_id: str,
    user: dict = Depends(get_current_user),
):
    """List IDE sessions for the current org. Works for any IDE plugin."""
    from plugins.ide.base_ide import BaseIDEPlugin

    _require_ide(plugin_id)
    org_id = user.get("org_id")
    if not org_id:
        return {"sessions": []}
    return BaseIDEPlugin.list_sessions(org_id, ide_type=plugin_id)


@router.get("/{plugin_id}/hooks")
async def ide_hooks(
    plugin_id: str,
    user: dict = Depends(get_current_user),
):
    """Return the default hook configuration for an IDE plugin."""
    p = _require_ide(plugin_id)
    return {"plugin_id": plugin_id, "hooks": p.get_default_hook_config()}


# ══════════════════════════════════════════════════════════════════════
# VCS Plugin sub-routes — generic for any VCS (GitHub, Azure DevOps, …)
# ══════════════════════════════════════════════════════════════════════


def _filter_repos_by_scope(user: dict, repos: list) -> list:
    """Drop repos the caller's JWT allowlist does not include.

    Returns the input list unchanged when the user is on ``repo_access_mode``
    ``"all"`` so we do not perturb existing single-tenant setups. The filter
    matches both ``full_name`` (``owner/repo``) and bare ``name`` for
    GitHub-style responses, and falls back to the raw ``id`` for VCS plugins
    that only echo back numeric identifiers.
    """
    mode = (user.get("repo_access_mode") or "all").lower()
    if mode != "allowlist":
        return repos
    allowed = {str(r).lower() for r in (user.get("repo_scopes") or [])}
    if not allowed:
        return []
    filtered = []
    for repo in repos:
        if not isinstance(repo, dict):
            continue
        candidates = {
            str(repo.get("full_name") or "").lower(),
            str(repo.get("name") or "").lower(),
        }
        if any(c and c in allowed for c in candidates):
            filtered.append(repo)
    return filtered


def _filter_repos_by_plugin_config(org_id: int, plugin_id: str, repos: list) -> list:
    """Apply an org-level repo allowlist stored on the plugin config.

    This is intentionally independent of the user's JWT repo scope. Demo orgs
    can share one GitHub App installation while still showing only the repos
    assigned to the active company.
    """
    try:
        with get_db_session() as session:
            row = PluginConfigRepository(session).get_for_org(org_id, plugin_id)
            provider_data = row.provider_data or {} if row else {}
    except Exception:
        logger.exception("Failed to load repo allowlist for org_id=%s plugin=%s", org_id, plugin_id)
        return repos

    allowed = {str(r).lower() for r in provider_data.get("allowed_repos") or []}
    prefixes = tuple(str(p).lower() for p in provider_data.get("allowed_repo_prefixes") or [])
    if not allowed and not prefixes:
        return repos

    filtered = []
    for repo in repos:
        if not isinstance(repo, dict):
            continue
        full_name = str(repo.get("full_name") or "").lower()
        name = str(repo.get("name") or "").lower()
        if (
            full_name in allowed
            or name in allowed
            or any(full_name.startswith(p) or name.startswith(p) for p in prefixes)
        ):
            filtered.append(repo)
    return filtered


@router.get("/{plugin_id}/repos")
async def list_repos(
    plugin_id: str,
    user: dict = Depends(get_current_user),
    organization: Optional[str] = Query(None),
    project: Optional[str] = Query(None),
    installation_id: Optional[int] = Query(None, description="Limit to a specific GitHub App installation"),
    _repo_perm: dict = Depends(require_org_permission("repositories", "read")),
):
    """List repositories for a VCS plugin using stored credentials.

    For GitHub App plugins with multiple connected organisations, this
    endpoint iterates over **all** active installations and merges results so
    the caller sees the full repository list across every connected GitHub org.
    An optional ``installation_id`` query parameter can be supplied to limit
    the response to a single installation.
    """
    from plugins.version_control.github.plugin import GitHubPlugin

    p = _require_vcs(plugin_id)
    org_id = _require_org(user)

    params: dict = {}
    if organization:
        params["organization"] = organization
    if project:
        params["project"] = project

    # For GitHub App (multi-installation) plugins, fetch repos from every
    # active installation so that all connected GitHub orgs are represented.
    if isinstance(p, GitHubPlugin) and p.supports(PluginCapability.APP_INSTALL):
        installation_ids = p.get_active_installation_ids(org_id)
        if not installation_ids:
            raise HTTPException(
                status_code=503,
                detail="VCS integration not connected. Ensure the GitHub App is installed.",
            )
        # Filter to a specific installation if requested
        if installation_id is not None:
            if installation_id not in installation_ids:
                raise HTTPException(status_code=404, detail="Installation not found or not active")
            installation_ids = [installation_id]

        all_repos: list = []
        seen_ids: set = set()
        for inst_id in installation_ids:
            cred = await p.ensure_credential_valid(org_id, installation_id=inst_id)
            if not cred.valid:
                continue
            repos = await p.list_repositories(cred.access_token, params)
            for repo in repos:
                repo_id = repo.get("id")
                if repo_id not in seen_ids:
                    seen_ids.add(repo_id)
                    repo["installation_id"] = inst_id
                    all_repos.append(repo)
        all_repos = _filter_repos_by_plugin_config(org_id, plugin_id, all_repos)
        all_repos = _filter_repos_by_scope(user, all_repos)
        return {"repositories": all_repos, "count": len(all_repos)}

    # Non-App-Install VCS plugins (OAuth, PAT, etc.)
    token = await _require_vcs_token(p, org_id)
    repos = await p.list_repositories(token, params)
    repos = _filter_repos_by_plugin_config(org_id, plugin_id, repos)
    repos = _filter_repos_by_scope(user, repos)
    return {"repositories": repos, "count": len(repos)}


@router.get("/{plugin_id}/branches")
async def list_branches(
    plugin_id: str,
    user: dict = Depends(get_current_user),
    repo_data: Optional[str] = Query(None, description="JSON-encoded repository data"),
):
    """List branches for a repository in a VCS plugin."""
    p = _require_vcs(plugin_id)
    org_id = _require_org(user)

    repository = _parse_repo_data(repo_data)
    owner = repository.get("owner")
    if isinstance(owner, dict):
        owner = owner.get("login")
    repo_name = repository.get("name")
    repo_full_name = repository.get("full_name") if isinstance(repository.get("full_name"), str) else None

    if plugin_id == "github":
        repository, owner, repo_name, repo_full_name = _validate_github_repo_data(repository)

    token = await _require_vcs_token(p, org_id, repo_full_name=repo_full_name)

    try:
        branches = await p.list_branches(token, repository)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        logger.warning(
            "vcs.list_branches.http_error plugin=%s repo=%s status=%s",
            plugin_id,
            repo_full_name or f"{owner}/{repo_name}",
            exc.response.status_code if exc.response is not None else "n/a",
        )
        raise _translate_vcs_http_error(
            exc,
            owner=str(owner or "unknown"),
            repo=str(repo_name or "unknown"),
            permission_hint="repository/branch read access",
        ) from exc
    return {"branches": branches, "count": len(branches)}


def _translate_vcs_http_error(
    exc: httpx.HTTPStatusError, *, owner: str, repo: str, permission_hint: str = "pull-request read permission"
) -> HTTPException:
    """Map an upstream provider HTTP error to a clear, actionable response.

    A bare ``raise_for_status()`` would otherwise bubble up as an opaque 500.
    The most common case is a 404 when the GitHub App is installed on the wrong
    org (or lacks access to the repo), so we surface that explicitly.
    """
    status_code = exc.response.status_code if exc.response is not None else 502
    if status_code == 404:
        return HTTPException(
            status_code=404,
            detail=(
                f"Repository '{owner}/{repo}' was not found. The GitHub App may "
                f"not be installed on '{owner}', or the installation does not "
                f"grant access to this repository."
            ),
        )
    if status_code in (401, 403):
        return HTTPException(
            status_code=403,
            detail=(
                f"Access to '{owner}/{repo}' was denied by the provider "
                f"(HTTP {status_code}). Verify the App installation and that it "
                f"has {permission_hint} for this repository."
            ),
        )
    return HTTPException(
        status_code=502,
        detail=(
            f"The version-control provider returned an unexpected error (HTTP {status_code}) for '{owner}/{repo}'."
        ),
    )


@router.get("/{plugin_id}/pulls")
async def list_pull_requests(
    plugin_id: str,
    owner: str,
    repo: str,
    user: dict = Depends(get_current_user),
    base: Optional[str] = Query(None),
    state: str = Query("open"),
):
    """List pull requests (VCS plugins that support it)."""
    p = _require_vcs(plugin_id)
    org_id = _require_org(user)
    token = await _require_vcs_token(p, org_id, repo_full_name=f"{owner}/{repo}")

    if not hasattr(p, "list_pull_requests"):
        raise HTTPException(status_code=400, detail=f"Plugin '{plugin_id}' does not support pull request listing")

    try:
        pulls = await p.list_pull_requests(token, owner, repo, base=base, state=state)
    except httpx.HTTPStatusError as exc:
        logger.warning(
            "vcs.list_pull_requests.http_error plugin=%s repo=%s/%s status=%s",
            plugin_id,
            owner,
            repo,
            exc.response.status_code if exc.response is not None else "n/a",
        )
        raise _translate_vcs_http_error(exc, owner=owner, repo=repo) from exc
    return {"pulls": pulls, "count": len(pulls)}


@router.get("/{plugin_id}/organizations")
async def list_vcs_organizations(
    plugin_id: str,
    user: dict = Depends(get_current_user),
):
    """List provider organizations (Azure DevOps, etc.)."""
    p = _require_vcs(plugin_id)
    org_id = _require_org(user)
    token = await _require_vcs_token(p, org_id)

    if not hasattr(p, "_list_organizations"):
        raise HTTPException(status_code=400, detail=f"Plugin '{plugin_id}' does not support organization listing")

    orgs = await p._list_organizations(token)
    return {"organizations": orgs, "count": len(orgs)}


@router.get("/{plugin_id}/projects")
async def list_vcs_projects(
    plugin_id: str,
    organization_name: str = Query(...),
    user: dict = Depends(get_current_user),
):
    """List projects within a provider organization."""
    p = _require_vcs(plugin_id)
    org_id = _require_org(user)
    token = await _require_vcs_token(p, org_id)

    if not hasattr(p, "_list_projects"):
        raise HTTPException(status_code=400, detail=f"Plugin '{plugin_id}' does not support project listing")

    projects = await p._list_projects(token, organization_name)
    return {"projects": projects, "count": len(projects)}


# ── Webhook Configuration ─────────────────────────────────────────────


class WebhookConfigRequest(BaseModel):
    event_type: str
    target_url: Optional[str] = None
    is_active: bool = True


@router.get("/{plugin_id}/webhooks/config")
async def list_webhook_config(
    plugin_id: str,
    user: dict = Depends(get_current_user),
    _ctx=_plug_admin,
):
    """List webhook event subscriptions for a plugin."""
    _get_plugin_or_404(plugin_id)
    org_id = _require_org(user)

    from database.repositories.document_repo import (
        WebhookSubscriptionRepository,
    )

    with get_db_session() as session:
        repo = WebhookSubscriptionRepository(session)
        subs = repo.list_for_plugin(org_id, plugin_id)

    return {
        "subscriptions": [s.to_dict() for s in subs],
        "count": len(subs),
    }


@router.post("/{plugin_id}/webhooks/config", status_code=201)
async def create_webhook_config(
    plugin_id: str,
    req: WebhookConfigRequest,
    user: dict = Depends(get_current_user),
    _ctx=_plug_admin,
):
    """Create or update a webhook event subscription."""
    _get_plugin_or_404(plugin_id)
    org_id = _require_org(user)

    from database.repositories.document_repo import (
        WebhookSubscriptionRepository,
    )

    with get_db_session() as session:
        repo = WebhookSubscriptionRepository(session)
        sub = repo.create(
            org_id=org_id,
            plugin_id=plugin_id,
            event_type=req.event_type,
            target_url=req.target_url,
            is_active=req.is_active,
            created_by=user.get("id"),
        )
        result = sub.to_dict()
    return result


@router.delete(
    "/{plugin_id}/webhooks/config/{sub_id}",
    status_code=204,
)
async def delete_webhook_config(
    plugin_id: str,
    sub_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_plug_admin,
):
    """Remove a webhook event subscription."""
    _get_plugin_or_404(plugin_id)
    org_id = _require_org(user)

    from database.repositories.document_repo import (
        WebhookSubscriptionRepository,
    )

    with get_db_session() as session:
        repo = WebhookSubscriptionRepository(session)
        sub = repo.get_subscription(org_id, plugin_id, sub_id)
        if not sub:
            raise HTTPException(
                status_code=404,
                detail="Subscription not found",
            )
        repo.delete(sub)


# ══════════════════════════════════════════════════════════════════════
# Chat Plugin sub-routes — generic for any chat provider (Slack, …)
# ══════════════════════════════════════════════════════════════════════


def _require_chat(plugin_id: str):
    from plugins.chat.base_chat import BaseChatPlugin

    p = _get_plugin_or_404(plugin_id)
    if not isinstance(p, BaseChatPlugin):
        raise HTTPException(status_code=400, detail=f"Plugin '{plugin_id}' is not a Chat plugin")
    return p


class SendMessageRequest(BaseModel):
    channel: str
    text: str
    blocks: Optional[list] = None
    thread_ts: Optional[str] = None


@router.get("/{plugin_id}/channels")
async def list_chat_channels(
    plugin_id: str,
    user: dict = Depends(get_current_user),
    _ctx=_plug_read,
):
    """List channels available in the connected chat workspace."""
    p = _require_chat(plugin_id)
    org_id = _require_org(user)
    channels = await p.list_channels(org_id)
    return {"channels": channels, "count": len(channels)}


@router.post("/{plugin_id}/send-message")
async def send_chat_message(
    plugin_id: str,
    req: SendMessageRequest,
    user: dict = Depends(get_current_user),
    _ctx=_plug_connect,
):
    """Send a message to a specific channel."""
    p = _require_chat(plugin_id)
    org_id = _require_org(user)
    result = await p.send_message(
        org_id,
        req.channel,
        req.text,
        blocks=req.blocks,
        thread_ts=req.thread_ts,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Failed to send message"))
    return result


@router.post("/{plugin_id}/send-notification")
async def send_chat_notification(
    plugin_id: str,
    req: SendNotificationRequest,
    user: dict = Depends(get_current_user),
    _ctx=_plug_connect,
):
    """Send a notification to the configured notification channel."""
    p = _require_chat(plugin_id)
    org_id = _require_org(user)
    result = await p.send_notification(
        org_id,
        req.text,
        channel=req.channel,
        blocks=req.blocks,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Failed to send notification"))
    return result


@router.get("/{plugin_id}/chat-config")
async def get_chat_config(
    plugin_id: str,
    user: dict = Depends(get_current_user),
    _ctx=_plug_read,
):
    """Return chat plugin config (e.g. notification channel)."""
    p = _require_chat(plugin_id)
    org_id = _require_org(user)
    if not hasattr(p, "get_full_config"):
        return {"config": {}}
    cfg = p.get_full_config(org_id) or {}
    return {"config": cfg}


@router.patch("/{plugin_id}/chat-config")
async def update_chat_config(
    plugin_id: str,
    req: UpdateChatConfigRequest,
    user: dict = Depends(get_current_user),
    _ctx=_plug_admin,
):
    """Update chat-specific config (e.g. notification channel).

    When ``notification_channel`` is supplied the plugin's
    ``resolve_and_join_channel`` is called first so that:
    - Channel names are resolved to IDs.
    - The bot auto-joins public channels (and private channels it has
      already been invited to).
    The resolved channel ID is what gets stored.
    """
    p = _require_chat(plugin_id)
    org_id = _require_org(user)

    updates: dict = {}

    if req.notification_channel is not None:
        raw_channel = req.notification_channel.strip()
        if raw_channel and hasattr(p, "resolve_and_join_channel"):
            resolve = await p.resolve_and_join_channel(org_id, raw_channel)
            if not resolve.get("ok"):
                raise HTTPException(status_code=400, detail=resolve.get("error", "Channel setup failed"))
            updates["notification_channel"] = resolve["channel_id"]
        else:
            updates["notification_channel"] = raw_channel

    if not updates:
        raise HTTPException(status_code=400, detail="No config fields provided")

    if hasattr(p, "update_config"):
        result = p.update_config(org_id, updates)
    else:
        raise HTTPException(status_code=400, detail="Plugin does not support config updates")
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Config update failed"))
    return result


# ── Generic on-prem / BYO routes ─────────────────────────────────────


@router.post("/{plugin_id}/webhooks/{org_id}")
async def receive_webhook_per_org(
    plugin_id: str,
    org_id: int,
    request: Request,
):
    """Per-org webhook endpoint for on-prem / BYO plugin installations.

    Unlike the global ``POST /{plugin_id}/webhooks`` which uses the
    platform-level app secret, this endpoint verifies the inbound
    signature against the per-org BYO secret stored in
    ``plugin_configs.config.byo.webhook_secret``.

    No env-secret fallback is attempted — if the org's BYO secret is not
    configured the request is rejected (401).  This is intentional: the
    per-org boundary must not be bypassable by a platform-level secret.

    The endpoint dispatches to ``plugin.handle_webhook`` with the resolved
    ``org_id`` after a successful signature check.
    """
    p = _get_plugin_or_404(plugin_id)
    if not p.supports(PluginCapability.WEBHOOKS):
        raise HTTPException(
            status_code=400,
            detail=f"Plugin '{plugin_id}' does not support webhooks",
        )

    try:
        body = await request.body()
    except ClientDisconnect:
        logger.debug(
            "receive_webhook_per_org: client disconnected before body read plugin=%s org=%s",
            plugin_id,
            org_id,
        )
        return Response(status_code=200)
    headers = request.headers

    # Per-org signature check — delegate to plugin.verify_webhook_signature
    # with org_id so it can load the BYO secret. Plugins that don't override
    # the default (returns True) bypass verification; this is safe for plugins
    # that haven't implemented BYO yet.
    try:
        sig_result = p.verify_webhook_signature(body, headers, org_id=org_id)
    except TypeError:
        # Plugin's verify_webhook_signature doesn't accept org_id kwarg yet.
        sig_result = p.verify_webhook_signature(body, headers)

    if isinstance(sig_result, tuple):
        ok, reason = sig_result
    else:
        ok, reason = bool(sig_result), "" if sig_result else "hmac_mismatch"

    if not ok:
        logger.warning(
            "per-org webhook rejected plugin=%s org=%s reason=%s",
            plugin_id,
            org_id,
            reason,
        )
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    result = await p.handle_webhook(org_id=org_id, payload=payload, headers=headers)

    if result.pop("_skip_persist", False):
        return JSONResponse(content=result)

    category = result.get("category", "")
    event_type = result.get("event_type", "")
    external_id = result.get("external_id", "")
    metadata = result.get("metadata")

    payload_hash = _hash_payload(body)
    with get_db_session() as session:
        dedup_window = datetime.now(timezone.utc) - timedelta(hours=1)
        duplicate = (
            session.query(WebhookEvent)
            .filter(
                WebhookEvent.org_id == org_id,
                WebhookEvent.payload_hash == payload_hash,
                WebhookEvent.created_at > dedup_window,
            )
            .first()
        )
        if duplicate:
            return JSONResponse(content={"status": "duplicate", "event_id": duplicate.id})

        event = WebhookEvent(
            org_id=org_id,
            source=plugin_id,
            category=category,
            event_type=event_type,
            external_id=external_id,
            metadata_payload=metadata,
            raw_payload=payload,
            payload_hash=payload_hash,
            status="received",
        )
        session.add(event)
        session.flush()
        event_id = event.id
        contract_dict = {
            "category": category,
            "event_type": event_type,
            "source": result.get("source", plugin_id),
            "external_id": external_id,
            "timestamp": result.get(
                "timestamp",
                datetime.now(timezone.utc).isoformat(),
            ),
            "metadata": metadata or {},
        }
        try:
            from services.brain_bridge.service import create_outbox_entry

            create_outbox_entry(session, webhook_event=event, contract_dict=contract_dict)
        except Exception:
            logger.exception("Failed to enqueue outbox entry for per-org webhook event_id=%s", event_id)

    _dispatch_async_processing(plugin_id, event_id, contract_dict)

    return JSONResponse(
        content={
            "status": result.get("status", "processed"),
            "event_id": event_id,
            "category": category,
            "event_type": event_type,
        }
    )


@router.get("/{plugin_id}/setup-assets")
async def get_setup_assets(
    plugin_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
    _ctx=_plug_read,
):
    """Return plugin-defined assets for the on-prem setup wizard.

    Delegates to ``plugin.get_setup_assets(org_id, params)`` where
    ``params`` is built from the request query string (minus ``org_id``).

    Returns ``{}`` for plugins that have not overridden ``get_setup_assets``.

    This is a generic endpoint — no plugin-specific routes are needed.
    Plugins return different payloads:

    - **Slack**: ``{"manifest": {...}, "create_app_url": "https://..."}``
    - **GitHub**: ``{"pat_scopes": {...}, "webhook_url": "https://..."}``
    - Others: ``{}``

    Only meaningful in ``DEPLOYMENT_MODE=on_prem``; returns ``{}`` in cloud
    mode for plugins that don't override ``get_setup_assets``.
    """
    p = _get_plugin_or_404(plugin_id)
    org_id = _require_org(user)

    # Build params from query string (exclude internal keys).
    params = {k: v for k, v in request.query_params.items() if k not in ("org_id",)}

    try:
        assets = await p.get_setup_assets(org_id, params)
    except Exception as exc:
        logger.warning("get_setup_assets plugin=%s org=%s error=%s", plugin_id, org_id, exc)
        raise HTTPException(status_code=500, detail=f"Failed to retrieve setup assets: {exc}")

    return assets


@router.post("/{plugin_id}/test-connection")
async def test_plugin_connection(
    plugin_id: str,
    user: dict = Depends(get_current_user),
    _ctx=_plug_read,
):
    """Run a live API probe for the plugin and return the result.

    Delegates to ``plugin.test_connection(org_id)`` which returns:
    ``{"ok": bool, "checked_at": iso8601, "details": str}``

    This is used by the setup UI's "Test Connection" button to validate
    credentials *before* persistence in the on-prem BYO wizard flow.

    Rate-limited to prevent abuse (the default rate-limit middleware applies).
    """
    p = _get_plugin_or_404(plugin_id)
    org_id = _require_org(user)

    try:
        result = await p.test_connection(org_id)
    except Exception as exc:
        logger.warning("test_connection plugin=%s org=%s error=%s", plugin_id, org_id, exc)
        result = {
            "ok": False,
            "checked_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
            "details": str(exc),
        }

    return result
