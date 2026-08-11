"""Postgres-backed store for generic connector configs.

Backed by the `generic_connector_config` table created in
`brain/infra/postgres/migrations/0001_init.sql`.
"""

from __future__ import annotations

import json
from typing import Any

import asyncpg

from extractors._framework.config import get_settings


class ConfigStore:
    _POOL: asyncpg.Pool | None = None

    async def _pool(self) -> asyncpg.Pool:
        if ConfigStore._POOL is None:
            s = get_settings()
            # Borrow from extractor settings; this DB is postgres-brain.
            dsn = getattr(
                s,
                "POSTGRES_BRAIN_DSN",
                "postgresql://brain_user:brain_pass@postgres-brain:5432/brain",
            )
            ConfigStore._POOL = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
        return ConfigStore._POOL

    async def load(self, config_id: str, *, org_id: int) -> dict[str, Any]:
        pool = await self._pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT config FROM generic_connector_config "
                "WHERE config_id = $1 AND org_id = $2",
                config_id,
                org_id,
            )
        if not row:
            raise KeyError(f"connector {config_id} not found for org {org_id}")
        cfg = row["config"]
        return cfg if isinstance(cfg, dict) else json.loads(cfg)

    async def upsert(self, config: dict[str, Any]) -> None:
        pool = await self._pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO generic_connector_config
                       (config_id, org_id, config, mode)
                   VALUES ($1, $2, $3::jsonb, $4)
                   ON CONFLICT (config_id, org_id) DO UPDATE
                   SET config = EXCLUDED.config,
                       mode   = EXCLUDED.mode,
                       updated_at = now()""",
                config["config_id"],
                config["org_id"],
                json.dumps(config),
                config.get("mode", "dry_run"),
            )

    async def list_polling_configs(self) -> list[dict[str, Any]]:
        pool = await self._pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT config FROM generic_connector_config "
                "WHERE config->>'transport' = 'polling'"
            )
        return [
            r["config"] if isinstance(r["config"], dict) else json.loads(r["config"])
            for r in rows
        ]
