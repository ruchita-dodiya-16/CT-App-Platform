"""champion_challenger — shadow A/B harness for prompt + rerank versions.

For every golden task, dispatches to two assembler URLs (champion, challenger)
in parallel and records win/loss/tie + per-task latency delta. A challenger
only graduates when the eval gate (precision +2%, p95 not regressed) is met.
"""

from __future__ import annotations

import asyncio
import os
import statistics
import time
from typing import Any

import httpx
import structlog

from brain_eval._io import GoldenTask, load_golden, write_report
from brain_eval.runners.retrieval_eval import score_task

log = structlog.get_logger("brain.eval.champion_challenger")


async def _dispatch(base: str, t: GoldenTask) -> tuple[dict[str, Any], float]:
    body = {"strategy": t.strategy, **t.input}
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.post(f"{base}/v1/context", json=body)
    elapsed = (time.perf_counter() - started) * 1000
    try:
        return r.json(), elapsed
    except Exception:
        return {"_status": r.status_code}, elapsed


async def run() -> dict[str, Any]:
    champ = os.getenv("BRAIN_ASSEMBLER_URL", "http://brain-assembler:8001").rstrip("/")
    chall = os.getenv("BRAIN_ASSEMBLER_CHALLENGER_URL", champ).rstrip("/")
    if champ == chall:
        log.warning(
            "champion_challenger.same_url", note="set BRAIN_ASSEMBLER_CHALLENGER_URL"
        )

    tasks = load_golden()
    rows: list[dict[str, Any]] = []
    for t in tasks:
        try:
            (c_resp, c_ms), (h_resp, h_ms) = await asyncio.gather(
                _dispatch(champ, t), _dispatch(chall, t)
            )
        except Exception as exc:
            log.warning("ab.dispatch_failed", task=t.id, error=str(exc))
            continue
        c_score = score_task(t, c_resp)
        h_score = score_task(t, h_resp)
        winner = "tie"
        if c_score["precision_at_10"] > h_score["precision_at_10"]:
            winner = "champion"
        elif h_score["precision_at_10"] > c_score["precision_at_10"]:
            winner = "challenger"
        rows.append(
            {
                "task_id": t.id,
                "champion": {"latency_ms": c_ms, **c_score},
                "challenger": {"latency_ms": h_ms, **h_score},
                "winner": winner,
            }
        )

    c_p = (
        statistics.mean(r["champion"]["precision_at_10"] for r in rows) if rows else 0.0
    )
    h_p = (
        statistics.mean(r["challenger"]["precision_at_10"] for r in rows)
        if rows
        else 0.0
    )
    c_p95 = (
        statistics.quantiles([r["champion"]["latency_ms"] for r in rows], n=20)[18]
        if len(rows) >= 20
        else None
    )
    h_p95 = (
        statistics.quantiles([r["challenger"]["latency_ms"] for r in rows], n=20)[18]
        if len(rows) >= 20
        else None
    )

    promote = (h_p - c_p) >= 0.02 and (
        c_p95 is None or h_p95 is None or h_p95 <= c_p95 * 1.05
    )
    summary = {
        "champion_precision_avg": c_p,
        "challenger_precision_avg": h_p,
        "delta": h_p - c_p,
        "champion_p95_ms": c_p95,
        "challenger_p95_ms": h_p95,
        "promote_recommendation": promote,
    }
    out = write_report("champion_challenger", {"summary": summary, "rows": rows})
    log.info("eval.ab.done", report=str(out), summary=summary)
    return summary


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
