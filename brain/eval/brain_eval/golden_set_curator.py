"""golden_set_curator — weekly cron promotes high-confidence labeled
production items into ``brain/eval/golden_set/_curated/``.

A "labeled item" is a (request, response, FeedbackAtom) triple from
production where the FeedbackAtom verdict is `correct` or `false_positive`.
Items with predicted_confidence in the high band are promoted to additional
golden tasks; mods are not retroactive (humans review additions).
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

import asyncpg
import structlog

log = structlog.get_logger("brain.eval.curator")
CURATED_DIR = Path(__file__).resolve().parent.parent / "golden_set" / "_curated"
CURATED_DIR.mkdir(parents=True, exist_ok=True)

PROMOTE_MIN_CONF = float(os.getenv("BRAIN_CURATE_MIN_CONF", "0.85"))
PROMOTE_MIN_AGREE = int(os.getenv("BRAIN_CURATE_MIN_AGREE", "3"))


async def run() -> dict[str, Any]:
    dsn = os.getenv(
        "BRAIN_PG_DSN", "postgresql://brain:brainpw@postgres-brain:5432/brain"
    )
    conn = await asyncpg.connect(dsn)
    rows = await conn.fetch(
        """
        SELECT target_atom_id, target_atom_type, query_text, passage_text,
               avg(predicted_confidence) AS pc, count(*) AS n
        FROM feedback
        WHERE created_at > now() - interval '7 days'
          AND verdict IN ('correct', 'false_positive')
        GROUP BY target_atom_id, target_atom_type, query_text, passage_text
        HAVING avg(predicted_confidence) >= $1
           AND count(*) >= $2
        """,
        PROMOTE_MIN_CONF,
        PROMOTE_MIN_AGREE,
    )
    await conn.close()

    promoted: list[str] = []
    for r in rows:
        task_id = f"curated_{int(time.time())}_{uuid.uuid4().hex[:8]}"
        body = {
            "id": task_id,
            "bucket": "curated",
            "strategy": "ide_guidance",
            "input": {"org_id": 1, "prompt": r["query_text"] or "", "files": []},
            "expectations": {
                "must_cite_atom_ids": [r["target_atom_id"]]
                if r["target_atom_id"]
                else [],
                "min_precision_at_10": 0.85,
                "max_hallucination_rate": 0.005,
            },
            "tags": ["auto-curated", str(r["target_atom_type"] or "unknown")],
        }
        out = CURATED_DIR / f"{task_id}.json"
        out.write_text(json.dumps(body, indent=2))
        promoted.append(task_id)

    log.info("eval.curator.done", promoted_count=len(promoted))
    return {"promoted": promoted}


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
