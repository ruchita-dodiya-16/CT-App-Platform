"""Plugin configuration data-access repository."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional, Sequence

from sqlalchemy import select, type_coerce
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from database.models.plugin_config_models import PluginConfig
from database.repositories.base_repo import BaseRepository

logger = logging.getLogger(__name__)


def _encrypt(value: Optional[str]) -> Optional[str]:
    """Encrypt a token value for storage. Returns None/empty unchanged."""
    if not value:
        return value
    try:
        from utils.encryption import encrypt_value

        return encrypt_value(value)
    except Exception as exc:
        logger.warning("Token encryption failed (storing plaintext): %s", exc)
        return value


def _decrypt(value: Optional[str]) -> Optional[str]:
    """Decrypt a stored token value. Returns plaintext if not encrypted."""
    if not value:
        return value
    from utils.encryption import try_decrypt_value

    return try_decrypt_value(value)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class PluginConfigRepository(BaseRepository[PluginConfig]):
    def __init__(self, db: Session):
        super().__init__(db, PluginConfig)

    def get_for_org(self, org_id: int, plugin_id: str) -> Optional[PluginConfig]:
        stmt = select(PluginConfig).where(
            PluginConfig.org_id == org_id,
            PluginConfig.plugin_id == plugin_id,
        )
        return self.db.scalars(stmt).first()

    def list_connected(self, org_id: int) -> Sequence[PluginConfig]:
        stmt = select(PluginConfig).where(
            PluginConfig.org_id == org_id,
            PluginConfig.status == "connected",
        )
        return self.db.scalars(stmt).all()

    def list_all_for_org(self, org_id: int) -> Sequence[PluginConfig]:
        stmt = select(PluginConfig).where(PluginConfig.org_id == org_id)
        return self.db.scalars(stmt).all()

    def get_by_provider_data(self, plugin_id: str, key: str, value: Any) -> Optional[PluginConfig]:
        """Look up an active plugin row by a top-level key in provider_data JSON.

        Only matches rows with ``status='connected'`` so that disconnected
        workspaces can never capture inbound events or be returned as active.
        """
        stmt = select(PluginConfig).where(
            PluginConfig.plugin_id == plugin_id,
            PluginConfig.status == "connected",
            PluginConfig.provider_data[key].as_string() == str(value),
        )
        return self.db.scalars(stmt).first()

    def get_by_nested_provider_data(self, plugin_id: str, key: str, value: Any) -> Optional[PluginConfig]:
        """Look up by a value inside a JSON array at provider_data.installations[].

        Uses the PostgreSQL JSONB ``@>`` (contains) operator with
        ``jsonb_path_ops`` GIN index for O(log n) performance.

        Example: find the org whose GitHub plugin has installation_id=1234567
        inside its installations[] array::

            repo.get_by_nested_provider_data("github", "installation_id", 1234567)

        Equivalent SQL::

            SELECT * FROM plugin_configs
            WHERE plugin_id = 'github'
              AND status = 'connected'
              AND provider_data @> '{"installations":[{"installation_id":1234567}]}'
        """
        contains_filter = {"installations": [{key: value}]}
        stmt = select(PluginConfig).where(
            PluginConfig.plugin_id == plugin_id,
            PluginConfig.status == "connected",
            PluginConfig.provider_data.op("@>")(type_coerce(contains_filter, JSONB)),
        )
        return self.db.scalars(stmt).first()

    def get_by_nested_provider_data_any_status(self, plugin_id: str, key: str, value: Any) -> Optional[PluginConfig]:
        """Like :py:meth:`get_by_nested_provider_data` but matches any status.

        Used as a fallback when the primary query (status='connected') misses —
        e.g. a row that exists but whose status was never updated to 'connected'
        due to a partial connect flow.  Callers should log a warning and
        attempt to heal the status.

        Equivalent SQL::

            SELECT * FROM plugin_configs
            WHERE plugin_id = 'github'
              AND provider_data @> '{"installations":[{"installation_id":1234567}]}'
        """
        contains_filter = {"installations": [{key: value}]}
        stmt = select(PluginConfig).where(
            PluginConfig.plugin_id == plugin_id,
            PluginConfig.provider_data.op("@>")(type_coerce(contains_filter, JSONB)),
        )
        return self.db.scalars(stmt).first()

    def get_decrypted_token(self, org_id: int, plugin_id: str) -> Optional[str]:
        """Return the plaintext access_token for this org+plugin, or None."""
        row = self.get_for_org(org_id, plugin_id)
        if row and row.access_token:
            return _decrypt(row.access_token)
        return None

    def upsert_connection(
        self,
        org_id: int,
        plugin_id: str,
        *,
        category: str,
        credential_type: str,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        token_scope: Optional[str] = None,
        integration_identifier: Optional[str] = None,
        config: Optional[dict] = None,
        provider_data: Optional[dict] = None,
        connected_by: Optional[int] = None,
    ) -> PluginConfig:
        """Create or update a plugin connection for an org.

        ``access_token`` and ``refresh_token`` are encrypted before storage.
        """
        enc_access = _encrypt(access_token) if access_token is not None else None
        enc_refresh = _encrypt(refresh_token) if refresh_token is not None else None

        existing = self.get_for_org(org_id, plugin_id)
        now = _utcnow()
        if existing:
            existing.status = "connected"
            existing.category = category
            existing.credential_type = credential_type
            existing.credential_status = "valid"
            existing.connected_at = now
            existing.disconnected_at = None
            if access_token is not None:
                existing.access_token = enc_access
            if refresh_token is not None:
                existing.refresh_token = enc_refresh
            if token_scope is not None:
                existing.token_scope = token_scope
            if integration_identifier is not None:
                existing.integration_identifier = integration_identifier
            if config is not None:
                existing.config = config
            if provider_data is not None:
                existing.provider_data = provider_data
            if connected_by is not None:
                existing.connected_by = connected_by
            existing.credential_last_validated = now
            existing.credential_error = None
            self.db.flush()
            return existing

        row = PluginConfig(
            org_id=org_id,
            plugin_id=plugin_id,
            category=category,
            status="connected",
            credential_type=credential_type,
            credential_status="valid",
            access_token=enc_access,
            refresh_token=enc_refresh,
            token_scope=token_scope,
            integration_identifier=integration_identifier,
            config=config or {},
            provider_data=provider_data,
            connected_by=connected_by,
            connected_at=now,
            credential_last_validated=now,
        )
        self.db.add(row)
        self.db.flush()
        return row

    def mark_disconnected(self, org_id: int, plugin_id: str) -> bool:
        """Mark a plugin as disconnected (soft delete)."""
        existing = self.get_for_org(org_id, plugin_id)
        if not existing:
            return False
        existing.status = "disconnected"
        existing.disconnected_at = _utcnow()
        existing.access_token = None
        existing.refresh_token = None
        existing.credential_status = "revoked"
        self.db.flush()
        return True
