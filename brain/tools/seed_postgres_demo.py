"""seed_postgres_demo — demo rows for Brain UI surfaces backed by postgres-brain.

Inserts:
  - review_queue: a few pending rows (atom ids that exist after seed_demo_change)
  - generic_connector_config: one dry_run connector for /brain/admin/connectors

Run after ``seed_demo_change.py`` so Neo4j atoms exist. Safe to re-run (upserts).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from typing import Any

import asyncpg
import structlog

log = structlog.get_logger("brain.tools.seed_postgres")

ORG_ID = 1
CHANGE_ID = "chg_8a2f"

DEMO_YAML = """config_id: demo_seed_connector
org_id: 1
transport: webhook
mode: dry_run
atom_type: discussion
event_kind: demo_ping
records_path: "$"
field_map:
  id: "$.id"
  payload.title: "$.title"
"""


def _dsn() -> str:
    host = os.environ.get("PGB_HOST", "localhost")
    port = os.environ.get("PGB_PORT", "5432")
    user = os.environ.get("PGB_USER", "brain")
    password = os.environ.get("PGB_PASSWORD", "brain-pg-please-change")
    database = os.environ.get("PGB_DATABASE", "brain")
    return f"postgresql://{user}:{password}@{host}:{port}/{database}"


async def main_async() -> None:
    conn = await asyncpg.connect(_dsn())
    try:
        # ── review_queue (pending triage) ─────────────────────────────────
        rows: list[tuple[str, str, float, str | None, str]] = [
            (
                "dec_1_pr_demo/auth_42",
                "decision",
                0.52,
                "Add CSRF token verification (demo low-confidence)",
                CHANGE_ID,
            ),
            (
                "code_1_demo_auth_backend_api_v1_routes_auth.py",
                "code",
                0.48,
                "backend/api/v1/routes/auth.py",
                CHANGE_ID,
            ),
            (
                "agent_1_unknown",
                "agent",
                0.55,
                "IDE agent action (demo uncertain band)",
                CHANGE_ID,
            ),
        ]
        for atom_id, atom_type, conf, summary, chg in rows:
            await conn.execute(
                """
                INSERT INTO review_queue
                    (org_id, atom_id, atom_type, confidence, summary, change_id,
                     surfaced_at, queued_at, status)
                VALUES ($1, $2, $3, $4, $5, $6, now(), now(), 'pending')
                ON CONFLICT (org_id, atom_id) DO UPDATE SET
                    atom_type = EXCLUDED.atom_type,
                    confidence = EXCLUDED.confidence,
                    summary = EXCLUDED.summary,
                    change_id = EXCLUDED.change_id,
                    status = 'pending',
                    reviewer = NULL,
                    decided_at = NULL,
                    triaged_at = NULL,
                    queued_at = now()
                """,
                ORG_ID,
                atom_id,
                atom_type,
                conf,
                summary,
                chg,
            )
        # ── generic connector (admin list) ────────────────────────────────
        parsed: dict[str, Any] = {
            "config_id": "demo_seed_connector",
            "org_id": ORG_ID,
            "transport": "webhook",
            "mode": "dry_run",
            "atom_type": "discussion",
            "event_kind": "demo_ping",
            "records_path": "$",
            "field_map": {
                "id": "$.id",
                "payload.title": "$.title",
            },
        }
        h = hashlib.sha256(DEMO_YAML.encode()).hexdigest()
        await conn.execute(
            """
            INSERT INTO generic_connector_config
                (config_id, org_id, name, spec_yaml, spec_hash, status,
                 created_by, mode, config)
            VALUES ($1, $2, $3, $4, $5, 'staging', $6, $7, $8::jsonb)
            ON CONFLICT (org_id, config_id) DO UPDATE SET
                spec_yaml = EXCLUDED.spec_yaml,
                spec_hash = EXCLUDED.spec_hash,
                mode = EXCLUDED.mode,
                config = EXCLUDED.config,
                updated_at = now(),
                status = 'staging',
                promoted_at = NULL
            """,
            "demo_seed_connector",
            ORG_ID,
            "demo_seed_connector",
            DEMO_YAML,
            h,
            "seed_postgres_demo",
            "dry_run",
            json.dumps(parsed),
        )
        log.info(
            "seed_postgres_demo.complete",
            review_rows=len(rows),
            connector="demo_seed_connector",
        )
    finally:
        await conn.close()


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
