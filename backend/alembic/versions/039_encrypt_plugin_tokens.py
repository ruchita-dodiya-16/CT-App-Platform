"""039 Encrypt existing plugin_configs tokens at rest

Revision ID: 039_encrypt_plugin_tokens
Revises: 038_forge_support
Create Date: 2026-05-22

Encrypts any plaintext ``access_token`` and ``refresh_token`` values in
``plugin_configs`` using the Fernet key from the ``ENCRYPTION_KEY``
environment variable.

* **Idempotent** — already-encrypted values are detected and skipped.
* **Graceful degradation** — if ``ENCRYPTION_KEY`` is not set, the
  migration logs a warning and exits cleanly (no data is modified).
* **Downgrade** — reverses the operation by decrypting every value that
  was encrypted by this migration (identified by the ``gAAAAA`` Fernet
  prefix).

Running in production
---------------------
1. Set ``ENCRYPTION_KEY`` before deploying.
2. Apply the migration: ``alembic upgrade head``.
3. All subsequent writes via ``PluginConfigRepository.upsert_connection``
   will be encrypted automatically.
"""

from __future__ import annotations

import logging
import os

import sqlalchemy as sa

from alembic import op

revision = "039_encrypt_plugin_tokens"
down_revision = "038_forge_support"
branch_labels = None
depends_on = None

logger = logging.getLogger(__name__)

_FERNET_PREFIX = "gAAAAA"  # all Fernet tokens start with this base64 prefix


def _get_fernet():
    """Return a Fernet instance if ENCRYPTION_KEY is configured, else None."""
    key = os.getenv("ENCRYPTION_KEY", "").strip()
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet

        return Fernet(key.encode())
    except Exception as exc:
        logger.error("Failed to initialise Fernet for migration: %s", exc)
        return None


def _is_encrypted(value: str) -> bool:
    return bool(value and value.startswith(_FERNET_PREFIX))


def upgrade() -> None:
    fernet = _get_fernet()
    if fernet is None:
        logger.warning(
            "039_encrypt_plugin_tokens: ENCRYPTION_KEY not set — "
            "skipping token encryption. Set ENCRYPTION_KEY and re-run "
            "the migration to encrypt existing tokens."
        )
        return

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, access_token, refresh_token "
            "FROM plugin_configs "
            "WHERE access_token IS NOT NULL OR refresh_token IS NOT NULL"
        )
    ).fetchall()

    updated = 0
    for row in rows:
        row_id, access_token, refresh_token = row
        updates: dict = {}

        if access_token and not _is_encrypted(access_token):
            updates["access_token"] = fernet.encrypt(access_token.encode()).decode()

        if refresh_token and not _is_encrypted(refresh_token):
            updates["refresh_token"] = fernet.encrypt(refresh_token.encode()).decode()

        if updates:
            set_clause = ", ".join(f"{k} = :{k}" for k in updates)
            bind.execute(
                sa.text(f"UPDATE plugin_configs SET {set_clause} WHERE id = :id"),
                {**updates, "id": row_id},
            )
            updated += 1

    logger.info("039_encrypt_plugin_tokens upgrade: encrypted %d row(s)", updated)


def downgrade() -> None:
    fernet = _get_fernet()
    if fernet is None:
        logger.warning("039_encrypt_plugin_tokens: ENCRYPTION_KEY not set — cannot decrypt tokens during downgrade.")
        return

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, access_token, refresh_token "
            "FROM plugin_configs "
            "WHERE access_token IS NOT NULL OR refresh_token IS NOT NULL"
        )
    ).fetchall()

    updated = 0
    for row in rows:
        row_id, access_token, refresh_token = row
        updates: dict = {}

        if access_token and _is_encrypted(access_token):
            try:
                updates["access_token"] = fernet.decrypt(access_token.encode()).decode()
            except Exception:
                pass

        if refresh_token and _is_encrypted(refresh_token):
            try:
                updates["refresh_token"] = fernet.decrypt(refresh_token.encode()).decode()
            except Exception:
                pass

        if updates:
            set_clause = ", ".join(f"{k} = :{k}" for k in updates)
            bind.execute(
                sa.text(f"UPDATE plugin_configs SET {set_clause} WHERE id = :id"),
                {**updates, "id": row_id},
            )
            updated += 1

    logger.info("039_encrypt_plugin_tokens downgrade: decrypted %d row(s)", updated)
