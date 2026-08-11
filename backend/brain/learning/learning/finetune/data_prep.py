"""Build query/passage/label triplets for reranker LoRA from FeedbackAtom rows.

Outputs to MinIO `brain-eval-fixtures/finetune/<run_id>/{train,val,test}.jsonl`.
"""

from __future__ import annotations

import json
import logging
import random
from datetime import UTC, datetime, timedelta
from io import BytesIO

from minio import Minio

from learning._db import pg
from learning.config import get_settings

log = logging.getLogger(__name__)


async def build_dataset(
    *, lookback_days: int = 90, min_samples: int = 200
) -> str | None:
    pool = await pg()
    cutoff = datetime.now(UTC) - timedelta(days=lookback_days)
    rows = await pool.fetch(
        """
        SELECT query_text, passage_text,
               (verdict IN ('correct','useful','approve'))::int AS label
        FROM feedback
        WHERE created_at >= $1
          AND query_text IS NOT NULL AND passage_text IS NOT NULL
        """,
        cutoff,
    )
    if len(rows) < min_samples:
        log.info("finetune.skip", extra={"n_rows": len(rows), "min": min_samples})
        return None

    random.shuffle(list(rows))
    n = len(rows)
    splits = {
        "train": rows[: int(0.8 * n)],
        "val": rows[int(0.8 * n) : int(0.9 * n)],
        "test": rows[int(0.9 * n) :],
    }
    get_settings()
    client = Minio(
        "minio:9000",
        access_key="brainminio",
        secret_key="brainminio-please-change",
        secure=False,
    )
    if not client.bucket_exists("brain-eval-fixtures"):
        client.make_bucket("brain-eval-fixtures")
    run_id = datetime.now(UTC).strftime("%Y%m%d_%H%M")
    for name, batch in splits.items():
        body = "\n".join(
            json.dumps(
                {
                    "query": r["query_text"],
                    "passage": r["passage_text"],
                    "label": int(r["label"]),
                }
            )
            for r in batch
        ).encode("utf-8")
        client.put_object(
            "brain-eval-fixtures",
            f"finetune/{run_id}/{name}.jsonl",
            data=BytesIO(body),
            length=len(body),
            content_type="application/jsonlines",
        )
    log.info("finetune.dataset_built", extra={"run_id": run_id, "n_total": n})
    return run_id
