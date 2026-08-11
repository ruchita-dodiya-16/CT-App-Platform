"""Find atoms with confidence in [LOW, HIGH] and enqueue them for human review."""

from __future__ import annotations

import logging

from learning._db import neo, pg
from learning.config import get_settings

log = logging.getLogger(__name__)


async def sample_uncertain(*, limit: int = 200) -> int:
    s = get_settings()
    driver = await neo()
    async with driver.session() as session:
        rows = await session.run(
            """
            MATCH (a:Atom)
            WITH a, coalesce(a.change_id_confidence, a.confidence) AS review_confidence
            WHERE a.type IN ['change','threat','external_intel','decision','verification']
              AND review_confidence >= $low AND review_confidence <= $high
              AND a.superseded_by IS NULL
            RETURN a.id AS id, a.org_id AS org_id, a.type AS type,
                   review_confidence AS confidence, a.summary AS summary,
                   a.change_id AS change_id
            ORDER BY abs(review_confidence - 0.55) ASC
            LIMIT $limit
            """,
            {"low": s.UNCERTAINTY_LOW, "high": s.UNCERTAINTY_HIGH, "limit": limit},
        )
        items = [dict(r) async for r in rows]

    if not items:
        return 0
    pool = await pg()
    n = 0
    async with pool.acquire() as conn:
        for it in items:
            await conn.execute(
                """
                INSERT INTO review_queue
                    (atom_id, org_id, atom_type, confidence, summary, change_id, queued_at, status)
                VALUES ($1, $2, $3, $4, $5, $6, now(), 'pending')
                ON CONFLICT (org_id, atom_id) DO NOTHING
                """,
                it["id"],
                int(it["org_id"]),
                it["type"],
                float(it["confidence"]),
                it.get("summary"),
                it.get("change_id"),
            )
            n += 1
    log.info("active_learning.queued", extra={"n": n})
    return n
