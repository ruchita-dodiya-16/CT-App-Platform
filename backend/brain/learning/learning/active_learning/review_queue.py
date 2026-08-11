"""Read API for the review queue (consumed by frontend ReviewQueue.tsx)."""

from __future__ import annotations

from typing import Any

from learning._db import pg


async def list_queue(
    *, org_id: int, status: str = "pending", limit: int = 100, offset: int = 0
) -> list[dict[str, Any]]:
    pool = await pg()
    rows = await pool.fetch(
        """
        SELECT atom_id, org_id, atom_type, confidence, summary, change_id,
               queued_at, status, reviewer, decided_at
        FROM review_queue
        WHERE org_id = $1 AND status = $2
        ORDER BY queued_at DESC
        LIMIT $3 OFFSET $4
        """,
        org_id,
        status,
        limit,
        offset,
    )
    return [dict(r) for r in rows]


async def decide(*, atom_id: str, org_id: int, reviewer: str, status: str) -> bool:
    pool = await pg()
    res = await pool.execute(
        """
        UPDATE review_queue
        SET status = $3, reviewer = $4, decided_at = now()
        WHERE atom_id = $1 AND org_id = $2
        """,
        atom_id,
        org_id,
        status,
        reviewer,
    )
    return res.endswith("UPDATE 1")
