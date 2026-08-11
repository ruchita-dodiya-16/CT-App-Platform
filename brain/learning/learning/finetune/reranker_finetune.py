"""LoRA fine-tune driver — orchestrates dataset build → training job → eval.

The actual training runs in an external job (vLLM-managed or HF TGI). We
call out via HTTP to a `finetune-runner` service. If the runner is not
configured, we record the intent and exit (V1 plan §11).
"""

from __future__ import annotations

import logging

import httpx

from learning.finetune.data_prep import build_dataset

log = logging.getLogger(__name__)

_TRAIN_RUNNER_URL = "http://finetune-runner:8080/run"


async def trigger_finetune() -> str | None:
    run_id = await build_dataset()
    if not run_id:
        return None
    payload = {
        "run_id": run_id,
        "base_model": "BAAI/bge-reranker-v2-m3",
        "dataset_uri": f"s3://brain-eval-fixtures/finetune/{run_id}/",
        "lora_rank": 16,
        "lora_alpha": 32,
        "epochs": 3,
        "lr": 1e-4,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as c:
            r = await c.post(_TRAIN_RUNNER_URL, json=payload)
            r.raise_for_status()
        log.info("finetune.run_started", extra={"run_id": run_id})
    except Exception as exc:
        log.warning(
            "finetune.runner_unavailable",
            extra={"run_id": run_id, "err": str(exc)},
        )
    return run_id
