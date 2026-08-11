"""Base plugin interface and credential lifecycle management."""

from __future__ import annotations

import hashlib
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set

from plugins.categories import CredentialType, PluginCapability, PluginCategory

logger = logging.getLogger(__name__)


def _enqueue_brain_backfill_for_connection(org_id: int, plugin_id: str, category: PluginCategory) -> None:
    """Best-effort historical Brain sync after a plugin connection is saved."""
    try:
        from services.brain_bridge import flags

        if not flags.enabled:
            return
        if category == PluginCategory.TICKET_ORCHESTRATION and flags.ticket_backfill:
            from tasks.ticket_backfill_tasks import backfill_org_tickets

            backfill_org_tickets.delay(org_id, plugin_id)
        elif category == PluginCategory.KNOWLEDGE_BASE and flags.docs_backfill:
            from tasks.docs_backfill_tasks import backfill_org_docs

            backfill_org_docs.delay(org_id, plugin_id)
    except Exception:
        logger.debug("brain_backfill_enqueue_failed", extra={"org_id": org_id, "plugin_id": plugin_id}, exc_info=True)


@dataclass
class CredentialPolicy:
    """Declares how a plugin's credentials behave."""

    credential_type: CredentialType
    supports_refresh: bool = False
    ttl_seconds: Optional[int] = None
    refresh_threshold_pct: float = 0.15
    validate_interval: int = 3600


@dataclass
class CredentialResult:
    """Outcome of a credential validation / refresh attempt."""

    valid: bool
    access_token: Optional[str] = None
    extras: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None


class BasePlugin(ABC):
    """Abstract base for all platform plugins.

    Every integration (GitHub, Slack, Jira, …) implements this interface.
    The plugin registry discovers subclasses automatically.

    Subclasses MUST implement ``connect``, ``disconnect``, and
    ``health_check``.  The default ``connect`` / ``disconnect``
    implementations persist state to ``PluginConfig`` via the repository
    layer so that each plugin only needs to add provider-specific
    validation logic.
    """

    plugin_id: str
    display_name: str
    category: PluginCategory
    capabilities: Set[PluginCapability]
    config_schema: Dict[str, Any] = {}
    credential_policy: CredentialPolicy = CredentialPolicy(credential_type=CredentialType.OAUTH)

    icon_url: Optional[str] = None
    color: Optional[str] = None
    description: Optional[str] = None

    # ── Core lifecycle ────────────────────────────────────────────────

    @abstractmethod
    async def connect(self, org_id: int, config: dict, *, user: Optional[dict] = None) -> dict:
        """Connect this plugin for an organization. Return connection metadata.

        Implementations should call ``self.persist_connection(...)`` to
        save credentials to the database.
        """
        ...

    @abstractmethod
    async def disconnect(self, org_id: int) -> None:
        """Disconnect this plugin for an organization.

        Implementations should call ``self.persist_disconnection(...)``
        to update the database.
        """
        ...

    @abstractmethod
    async def health_check(self, org_id: int) -> dict:
        """Return ``{"healthy": True/False, ...}``."""
        ...

    # ── DB persistence helpers ────────────────────────────────────────

    def persist_connection(
        self,
        org_id: int,
        *,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        token_scope: Optional[str] = None,
        integration_identifier: Optional[str] = None,
        config: Optional[dict] = None,
        provider_data: Optional[dict] = None,
        connected_by: Optional[int] = None,
    ) -> Any:
        """Write the connection to ``plugin_configs``. Returns the row."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.upsert_connection(
                org_id=org_id,
                plugin_id=self.plugin_id,
                category=self.category.value,
                credential_type=self.credential_policy.credential_type.value,
                access_token=access_token,
                refresh_token=refresh_token,
                token_scope=token_scope,
                integration_identifier=integration_identifier,
                config=config,
                provider_data=provider_data,
                connected_by=connected_by,
            )
            result = {
                "id": row.id,
                "plugin_id": row.plugin_id,
                "status": row.status,
                "integration_identifier": row.integration_identifier,
            }
        _enqueue_brain_backfill_for_connection(org_id, self.plugin_id, self.category)
        return result

    def persist_disconnection(self, org_id: int) -> bool:
        """Mark the connection as disconnected in the DB."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            return repo.mark_disconnected(org_id, self.plugin_id)

    def get_stored_token(self, org_id: int) -> Optional[str]:
        """Retrieve and decrypt the stored access token for this plugin + org."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from utils.encryption import try_decrypt_value

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, self.plugin_id)
            if row and row.status == "connected" and row.access_token:
                return try_decrypt_value(row.access_token)
        return None

    def get_connection_status(self, org_id: int) -> dict:
        """Return connection status from DB for this plugin + org."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, self.plugin_id)
            if not row:
                return {"connected": False, "status": "not_configured"}
            return {
                "connected": row.status == "connected",
                "status": row.status,
                "integration_identifier": row.integration_identifier,
                "connected_at": row.connected_at.isoformat() if row.connected_at else None,
                "credential_status": row.credential_status,
            }

    # ── Optional hooks (override as needed) ───────────────────────────

    def is_global_webhook_event(self, payload: dict) -> bool:
        """Return True if this payload doesn't belong to any specific org (e.g. url_verification)."""
        return False

    def resolve_org_id(self, payload: dict, headers: dict) -> Optional[int]:
        """Resolve the org_id from the payload/headers if not passed in query params."""
        return None

    def verify_webhook_signature(self, body: bytes, headers: dict) -> tuple[bool, str] | bool:
        """Verify the inbound webhook payload signature.

        **APP_INSTALL plugins** MUST override this and return a
        ``(ok: bool, reason: str)`` tuple where *reason* is a short
        machine-readable string (e.g. ``ok``, ``hmac_mismatch``,
        ``secret_not_set``).  The ``receive_webhook`` route unpacks the
        tuple and includes *reason* in the rejection log.

        **Non-APP_INSTALL plugins** may return a plain ``bool``; the route
        never calls this for them (it uses ``_verify_webhook_signature``
        instead).

        Default: returns ``True`` (no verification required).
        """
        return True

    async def get_setup_assets(self, org_id: int, params: dict) -> dict:
        """Return plugin-defined assets for the on-prem setup wizard.

        Called by ``GET /v1/plugins/{plugin_id}/setup-assets``.  Plugins
        with on-prem flows override this to return things like:
        - Slack: ``{"manifest": {...}, "create_app_url": "https://..."}``
        - GitHub: ``{"pat_scopes": {...}, "webhook_url": "https://..."}``

        Default returns ``{}`` — safe for plugins not in the BYO roll-out.
        """
        return {}

    async def test_connection(self, org_id: int) -> dict:
        """Run a lightweight live-API probe and report the result.

        Called by ``POST /v1/plugins/{plugin_id}/test-connection``.
        Returns ``{"ok": bool, "checked_at": iso8601, "details": str}``.

        Default delegates to ``health_check``; plugins may override for a
        faster / more targeted check.
        """
        checked_at = datetime.now(timezone.utc).isoformat()
        try:
            result = await self.health_check(org_id)
            return {
                "ok": bool(result.get("healthy", False)),
                "checked_at": checked_at,
                "details": result.get("status", ""),
            }
        except Exception as exc:
            return {
                "ok": False,
                "checked_at": checked_at,
                "details": str(exc),
            }

    # ── BYO secret storage helpers ────────────────────────────────────

    def _save_secret_config(
        self,
        org_id: int,
        secrets: Dict[str, str],
        public: Optional[Dict[str, Any]] = None,
        *,
        status: Optional[str] = None,
    ) -> None:
        """Encrypt secret fields and persist to ``plugin_configs.config.byo``.

        ``secrets`` — dict of ``{key: plaintext_value}``; stored as
        ``config.byo.<key>_enc`` after Fernet encryption.

        ``public`` — dict of ``{key: value}``; stored as ``config.byo.<key>``
        in plaintext (safe for non-secret metadata such as ``deployment_type``
        or ``webhook_url``).

        Secret values are fingerprinted (sha256[:8]) for audit logging but
        never logged in clear.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from utils.encryption import encrypt_value

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, self.plugin_id)
            existing_config = (row.config or {}) if row else {}
            byo = dict(existing_config.get("byo", {}))

            for key, value in (secrets or {}).items():
                if value:
                    fp = hashlib.sha256(value.encode()).hexdigest()[:8]
                    logger.debug(
                        "saving secret plugin=%s org=%s key=%s fp=%s",
                        self.plugin_id,
                        org_id,
                        key,
                        fp,
                    )
                    byo[f"{key}_enc"] = encrypt_value(value)

            for key, value in (public or {}).items():
                byo[key] = value

            new_config = {**existing_config, "byo": byo}

            if row:
                row.config = new_config
                if status:
                    row.status = status
                session.flush()
            else:
                repo.upsert_connection(
                    org_id=org_id,
                    plugin_id=self.plugin_id,
                    category=self.category.value,
                    credential_type=self.credential_policy.credential_type.value,
                    config=new_config,
                    **({} if not status else {}),
                )

    def _load_secret_config(self, org_id: int) -> Dict[str, Any]:
        """Load and decrypt BYO secrets from ``plugin_configs.config.byo``.

        Returns a flat dict with all public keys and all secret keys decrypted
        (without the ``_enc`` suffix).  If the row does not exist or has no
        ``byo`` sub-dict, returns ``{}``.
        """
        from utils.encryption import try_decrypt_value

        row = self._get_plugin_config(org_id)
        if not row or not row.config:
            return {}
        byo = row.config.get("byo", {})
        result: Dict[str, Any] = {}
        for key, value in byo.items():
            if key.endswith("_enc") and value:
                plain_key = key[:-4]
                result[plain_key] = try_decrypt_value(value)
            else:
                result[key] = value
        return result

    def get_app_install_url(self) -> str:
        """Return the URL that starts the App installation flow.

        Plugins with ``PluginCapability.APP_INSTALL`` MUST override this.
        The generic ``/{plugin_id}/app/install`` route redirects the browser
        to this URL so that the user can choose which organisation to install
        the App on.

        Raises ``NotImplementedError`` by default so callers receive a clear
        error rather than a silent failure.
        """
        raise NotImplementedError(
            f"Plugin '{self.plugin_id}' does not implement get_app_install_url(). "
            "Override this method for APP_INSTALL plugins."
        )

    def get_app_manage_url(self, installation: dict) -> Optional[str]:
        """Return a provider URL to manage a specific App installation.

        Used by the UI to deep-link the user to the provider's installation
        settings page (e.g. to change selected repositories, review
        permissions, or uninstall the App).

        ``installation`` is the dict stored in
        ``plugin_configs.provider_data.installations[]`` (or an item from
        :py:meth:`list_app_installations`).

        Default returns ``None``; App plugins SHOULD override.
        """
        return None

    async def list_app_installations(self, org_id: int) -> list[dict]:
        """List all App installations visible to this platform.

        Used as a fallback linking flow when the provider's ``Setup URL``
        callback is not configured (or unreachable in local dev).  The
        frontend can call this to show the user which installations are
        available and allow them to link one manually.

        Each returned item SHOULD include at least:

        - ``installation_id`` (int)
        - ``account_login`` (str)
        - ``account_type`` (str) — ``"Organization"`` or ``"User"``
        - ``repository_selection`` (str) — ``"all"`` or ``"selected"``
        - ``linked_to_org_id`` (Optional[int]) — which platform org (if any)
          has already linked this installation

        Plugins with ``PluginCapability.APP_INSTALL`` SHOULD override this.
        Default implementation returns an empty list so non-App plugins are
        unaffected.
        """
        return []

    async def handle_webhook(self, org_id: Optional[int], payload: dict, headers: dict) -> dict:
        """Process an inbound webhook event. Override per plugin.

        ``org_id`` may be ``None`` for ``APP_INSTALL`` plugins when the
        event is a lifecycle event (e.g. ``installation.created``) and the
        installation has not yet been linked to a platform org.  Lifecycle
        handlers should return ``{"_skip_persist": True, ...}`` so the
        generic route does not try to write a ``WebhookEvent`` row.
        """
        return {"status": "ignored"}

    # ── Credential lifecycle ──────────────────────────────────────────

    async def ensure_credential_valid(
        self,
        org_id: int,
        *,
        repo_full_name: Optional[str] = None,
        **kwargs,
    ) -> CredentialResult:
        """Called before every API call. MUST return a valid token or error.

        Default implementation reads from plugin_configs.access_token and
        checks credential_expires_at. Plugins with custom token management
        (e.g. GitHub App JWT -> installation token) MUST override this.
        """
        from utils.encryption import try_decrypt_value

        row = self._get_plugin_config(org_id)
        if not row or row.status != "connected":
            return CredentialResult(valid=False, error="not_connected")
        raw_token = row.access_token if row else None
        if not raw_token:
            return CredentialResult(valid=False, error="no_token")
        # Transparently decrypt token stored by upsert_connection.
        token = try_decrypt_value(raw_token)
        if row and row.credential_expires_at:
            expires_at = row.credential_expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= datetime.now(timezone.utc):
                raw_refresh = row.refresh_token
                refresh_token = try_decrypt_value(raw_refresh) if raw_refresh else None
                refreshed = await self.refresh_credential(
                    org_id,
                    {
                        "access_token": token,
                        "refresh_token": refresh_token,
                    },
                )
                if refreshed and refreshed.get("access_token"):
                    return CredentialResult(
                        valid=True,
                        access_token=refreshed["access_token"],
                    )
                return CredentialResult(valid=False, error="token_expired_refresh_failed")
        return CredentialResult(valid=True, access_token=token)

    def _get_plugin_config(self, org_id: int) -> Optional[Any]:
        """Read the full plugin_configs row for this org + plugin."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            return PluginConfigRepository(session).get_for_org(org_id, self.plugin_id)

    def update_credential_status(
        self,
        org_id: int,
        *,
        status: str,
        expires_at: Optional[datetime] = None,
        error: Optional[str] = None,
    ) -> None:
        """Update credential metadata in plugin_configs (generic)."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, self.plugin_id)
            if not row:
                return
            row.credential_status = status
            if expires_at is not None:
                row.credential_expires_at = expires_at
            if error is not None:
                row.credential_error = error
            elif status == "valid":
                row.credential_error = None
            row.credential_last_validated = datetime.now(timezone.utc).replace(tzinfo=None)
            session.flush()

    async def refresh_credential(self, org_id: int, current: dict) -> Optional[dict]:
        """Plugin-specific refresh/re-issue. Override per plugin."""
        return None

    async def validate_credential(self, org_id: int, credential: str) -> bool:
        """Lightweight liveness check (e.g., ``GET /user``). Override per plugin."""
        return True

    async def on_credential_expired(self, org_id: int, reason: str) -> None:
        """Irrecoverable failure — notify, pause agents, log audit."""
        pass

    # ── Helpers ────────────────────────────────────────────────────────

    def supports(self, cap: PluginCapability) -> bool:
        return cap in self.capabilities

    @property
    def meta(self) -> dict:
        from core.config import get_settings

        manifest = getattr(self, "_manifest", None)

        if manifest:
            mode = get_settings().DEPLOYMENT_MODE

            # Resolve connect_flow for this mode.
            if manifest.connect_flows and mode in manifest.connect_flows:
                active_flow = manifest.connect_flows[mode]
            elif manifest.connect_flows and "cloud" in manifest.connect_flows:
                # On-prem hasn't been configured yet — fall back to cloud.
                active_flow = manifest.connect_flows["cloud"]
            else:
                active_flow = manifest.connect_flow

            # Resolve setup_sections for this mode.
            if manifest.setup_sections_by_mode and mode in manifest.setup_sections_by_mode:
                active_sections = manifest.setup_sections_by_mode[mode]
            elif manifest.setup_sections_by_mode and "cloud" in manifest.setup_sections_by_mode:
                active_sections = manifest.setup_sections_by_mode["cloud"]
            else:
                active_sections = [s.model_dump(exclude_none=True) for s in manifest.setup_sections]

            d = {
                "id": manifest.plugin_id,
                "name": manifest.display_name,
                "category": manifest.category,
                "capabilities": manifest.capabilities,
                "credential_type": manifest.credential_type,
                "supports_refresh": manifest.supports_refresh,
                "config_schema": self.config_schema,
                "order": manifest.order,
                "status": manifest.status,
                "connect_flow": active_flow,
                "setup_sections": active_sections,
                "scopes_display": [s.model_dump() for s in manifest.scopes_display],
                "deployment_mode": mode,
            }
            if manifest.icon_url:
                d["icon_url"] = manifest.icon_url
            if manifest.color:
                d["color"] = manifest.color
            if manifest.description:
                d["description"] = manifest.description
            if manifest.icon_needs_light_bg:
                d["icon_needs_light_bg"] = True
            if manifest.status_label:
                d["status_label"] = manifest.status_label
            if manifest.admin_required:
                d["admin_required"] = True
            if manifest.admin_note:
                d["admin_note"] = manifest.admin_note
        else:
            mode = get_settings().DEPLOYMENT_MODE
            d = {
                "id": self.plugin_id,
                "name": self.display_name,
                "category": self.category.value,
                "capabilities": [c.value for c in self.capabilities],
                "credential_type": self.credential_policy.credential_type.value,
                "supports_refresh": self.credential_policy.supports_refresh,
                "config_schema": self.config_schema,
                "deployment_mode": mode,
            }
            if self.icon_url:
                d["icon_url"] = self.icon_url
            if self.color:
                d["color"] = self.color
            if self.description:
                d["description"] = self.description

        return d
