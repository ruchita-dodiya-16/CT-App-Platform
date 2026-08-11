"""Three-tier credential lifecycle manager.

Tier 1 — Inline: Before each plugin API call, check if the credential
         is still valid using cached state. Fast path (<1ms).
Tier 2 — Proactive: Celery beat task runs periodically to refresh
         credentials approaching expiry and validate long-lived ones.
Tier 3 — Event-driven: When a plugin API call fails with 401/403,
         immediately trigger re-validation and refresh.

This service works with any CredentialType (OAuth, PAT, bot token,
API key, app private key) via the CredentialPolicy declared on each
BasePlugin.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from plugins.base import BasePlugin, CredentialResult

logger = logging.getLogger(__name__)


class CredentialManager:
    """Manages the credential lifecycle for all plugin types."""

    @staticmethod
    async def ensure_valid(
        plugin: BasePlugin,
        org_id: int,
        stored_credential: Optional[dict],
        expires_at: Optional[datetime] = None,
        last_validated: Optional[datetime] = None,
    ) -> CredentialResult:
        """Tier 1: Inline credential check before API calls.

        Returns a CredentialResult. If the credential needs refresh,
        attempts it transparently. Callers should update the DB with
        any new credential data returned in result.extras.
        """
        policy = plugin.credential_policy
        now = datetime.now(timezone.utc)

        if not stored_credential:
            return CredentialResult(valid=False, error="No credential stored")

        if expires_at and policy.ttl_seconds:
            remaining = (expires_at - now).total_seconds()
            threshold = policy.ttl_seconds * policy.refresh_threshold_pct

            if remaining <= 0:
                if policy.supports_refresh:
                    return await CredentialManager._try_refresh(plugin, org_id, stored_credential)
                return CredentialResult(valid=False, error="Credential expired")

            if remaining <= threshold and policy.supports_refresh:
                result = await CredentialManager._try_refresh(plugin, org_id, stored_credential)
                if result.valid:
                    return result

        if last_validated and policy.validate_interval:
            since_validation = (now - last_validated).total_seconds()
            if since_validation < policy.validate_interval:
                token = stored_credential.get("access_token", "")
                return CredentialResult(valid=True, access_token=token)

        try:
            token = stored_credential.get("access_token", "")
            is_valid = await plugin.validate_credential(org_id, token)
            if is_valid:
                return CredentialResult(
                    valid=True,
                    access_token=token,
                    extras={"validated_at": now.isoformat()},
                )
            if policy.supports_refresh:
                return await CredentialManager._try_refresh(plugin, org_id, stored_credential)
            return CredentialResult(valid=False, error="Credential validation failed")
        except Exception as e:
            logger.warning(
                "Credential validation error for %s org=%d: %s",
                plugin.plugin_id,
                org_id,
                e,
            )
            token = stored_credential.get("access_token", "")
            return CredentialResult(
                valid=True,
                access_token=token,
                extras={"validation_deferred": True, "error": str(e)},
            )

    @staticmethod
    async def _try_refresh(
        plugin: BasePlugin,
        org_id: int,
        stored_credential: dict,
    ) -> CredentialResult:
        """Attempt credential refresh using the plugin's implementation."""
        try:
            new_creds = await plugin.refresh_credential(org_id, stored_credential)
            if new_creds:
                return CredentialResult(
                    valid=True,
                    access_token=new_creds.get("access_token"),
                    extras={"refreshed": True, "new_credentials": new_creds},
                )
            return CredentialResult(valid=False, error="Refresh returned no credentials")
        except Exception as e:
            logger.error("Credential refresh failed for %s org=%d: %s", plugin.plugin_id, org_id, e)
            return CredentialResult(valid=False, error=f"Refresh failed: {e}")

    @staticmethod
    async def handle_auth_failure(
        plugin: BasePlugin,
        org_id: int,
        stored_credential: Optional[dict],
        http_status: int,
    ) -> CredentialResult:
        """Tier 3: Event-driven re-validation after an API auth failure."""
        if http_status not in (401, 403):
            return CredentialResult(valid=True)

        logger.info("Auth failure (HTTP %d) for %s org=%d — re-validating", http_status, plugin.plugin_id, org_id)

        if not stored_credential:
            await plugin.on_credential_expired(org_id, f"HTTP {http_status} with no stored credential")
            return CredentialResult(valid=False, error="No credential to re-validate")

        if plugin.credential_policy.supports_refresh:
            result = await CredentialManager._try_refresh(plugin, org_id, stored_credential)
            if result.valid:
                return result

        await plugin.on_credential_expired(org_id, f"HTTP {http_status} — refresh failed or unsupported")
        return CredentialResult(valid=False, error=f"Credential invalidated by HTTP {http_status}")

    @staticmethod
    def needs_proactive_refresh(
        plugin: BasePlugin,
        expires_at: Optional[datetime],
        last_validated: Optional[datetime],
    ) -> bool:
        """Tier 2 helper: Check if a credential should be refreshed by the Celery beat task."""
        policy = plugin.credential_policy
        now = datetime.now(timezone.utc)

        if expires_at and policy.ttl_seconds:
            remaining = (expires_at - now).total_seconds()
            threshold = policy.ttl_seconds * policy.refresh_threshold_pct
            if remaining <= threshold:
                return True

        if policy.validate_interval and last_validated:
            since = (now - last_validated).total_seconds()
            if since >= policy.validate_interval:
                return True

        if policy.validate_interval and not last_validated:
            return True

        return False
