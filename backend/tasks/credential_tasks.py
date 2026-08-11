"""Celery tasks for proactive credential lifecycle management (Tier 2).

The ``maintain_plugin_credentials`` task runs on a periodic schedule
(Celery beat) and checks all active plugin configurations for credentials
that need refresh or re-validation.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def maintain_plugin_credentials():
    """Proactive credential maintenance — runs via Celery beat.

    For each active PluginConfig:
    1. Load the plugin from the registry
    2. Check if credential needs refresh or validation
    3. Execute refresh/validation and update the DB

    Uses a single event loop to run all async credential checks concurrently.
    """
    from database.db import SessionLocal
    from plugins.registry import PluginRegistry
    from services.credential_manager import CredentialManager

    db = SessionLocal()
    try:
        from database.models.plugin_config_models import PluginConfig

        configs = db.query(PluginConfig).filter(PluginConfig.status == "connected").all()

        eligible: list[tuple] = []
        for config in configs:
            plugin = PluginRegistry.get(config.plugin_id)
            if not plugin:
                logger.warning("Plugin %s not found in registry, skipping", config.plugin_id)
                continue

            if not CredentialManager.needs_proactive_refresh(
                plugin,
                config.credential_expires_at,
                config.credential_last_validated,
            ):
                continue

            stored = {}
            if config.credentials:
                from core.security import decrypt_field

                try:
                    stored = json.loads(decrypt_field(config.credentials))
                except Exception:
                    stored = {"access_token": config.credentials}

            eligible.append((config, plugin, stored))

        if not eligible:
            logger.info("Credential maintenance complete: refreshed=0 failed=0 total=%d", len(configs))
            return {"refreshed": 0, "failed": 0, "total": len(configs)}

        loop = asyncio.new_event_loop()
        try:
            results = loop.run_until_complete(_gather_credential_checks(eligible, CredentialManager))
        finally:
            loop.close()

        refreshed = 0
        failed = 0

        for (config, plugin, _stored), result_or_exc in zip(eligible, results):
            if isinstance(result_or_exc, Exception):
                logger.error(
                    "Credential maintenance failed for plugin=%s org=%d: %s",
                    config.plugin_id,
                    config.org_id,
                    result_or_exc,
                )
                config.credential_status = "error"
                config.credential_error = str(result_or_exc)[:500]
                db.commit()
                failed += 1
                continue

            result = result_or_exc
            now = datetime.now(timezone.utc)
            if result.valid:
                config.credential_status = "valid"
                config.credential_last_validated = now
                config.credential_error = None

                if result.extras.get("refreshed") and result.extras.get("new_credentials"):
                    from core.security import encrypt_field

                    config.credentials = encrypt_field(json.dumps(result.extras["new_credentials"]))
                    if plugin.credential_policy.ttl_seconds:
                        from shared.datetime_utils import add_seconds

                        config.credential_expires_at = add_seconds(now, plugin.credential_policy.ttl_seconds)
                refreshed += 1
            else:
                config.credential_status = "invalid"
                config.credential_error = result.error
                failed += 1

            db.commit()

        logger.info("Credential maintenance complete: refreshed=%d failed=%d total=%d", refreshed, failed, len(configs))
        return {"refreshed": refreshed, "failed": failed, "total": len(configs)}

    finally:
        db.close()


async def _gather_credential_checks(eligible, credential_manager):
    """Run all credential checks concurrently via gather."""
    tasks = [
        credential_manager.ensure_valid(
            plugin=plugin,
            org_id=config.org_id,
            stored_credential=stored,
            expires_at=config.credential_expires_at,
            last_validated=config.credential_last_validated,
        )
        for config, plugin, stored in eligible
    ]
    return await asyncio.gather(*tasks, return_exceptions=True)
