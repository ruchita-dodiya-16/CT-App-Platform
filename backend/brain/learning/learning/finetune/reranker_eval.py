"""Compare candidate reranker checkpoint vs current champion on the held-out
test set. Promotes only if precision@10 improves by RERANKER_EVAL_DELTA.
"""

from __future__ import annotations

import json
import logging
from io import BytesIO
from typing import Any

from minio import Minio

from learning._db import pg
from learning.config import get_settings

log = logging.getLogger(__name__)


def _precision_at_k(results: list[dict[str, Any]], k: int = 10) -> float:
    if not results:
        return 0.0
    hits = sum(1 for r in results[:k] if r.get("label") == 1)
    return hits / k


async def evaluate_and_maybe_promote(
    *, run_id: str, current_p10: float, candidate_results: list[dict[str, Any]]
) -> dict[str, Any]:
    s = get_settings()
    cand_p10 = _precision_at_k(candidate_results)
    delta = cand_p10 - current_p10
    promote = delta >= s.RERANKER_EVAL_DELTA

    pool = await pg()
    await pool.execute(
        """
        INSERT INTO reranker_runs (run_id, candidate_p10, current_p10, delta, promoted, evaluated_at)
        VALUES ($1, $2, $3, $4, $5, now())
        """,
        run_id,
        cand_p10,
        current_p10,
        delta,
        promote,
    )
    if promote:
        client = Minio(
            "minio:9000",
            access_key="brainminio",
            secret_key="brainminio-please-change",
            secure=False,
        )
        body = json.dumps({"active_checkpoint": run_id}).encode("utf-8")
        client.put_object(
            "brain-artifacts",
            "reranker/active.json",
            data=BytesIO(body),
            length=len(body),
            content_type="application/json",
        )
    log.info(
        "finetune.eval_done",
        extra={"run_id": run_id, "delta": delta, "promote": promote},
    )
    return {"run_id": run_id, "promote": promote, "delta": delta, "p10": cand_p10}
