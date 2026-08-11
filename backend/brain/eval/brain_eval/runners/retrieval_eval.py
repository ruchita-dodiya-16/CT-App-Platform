"""Retrieval evaluation — precision@10 + must_cite recall + latency p95.

Run as: ``python -m brain_eval.runners.retrieval_eval``.
Emits Prometheus metrics + JSON report under brain/eval/reports/.
"""

from __future__ import annotations

import asyncio
import os
import statistics
from typing import Any

import structlog
from prometheus_client import CollectorRegistry, Gauge, push_to_gateway

from brain_eval._io import GoldenTask, call_strategy, load_golden, write_report

log = structlog.get_logger("brain.eval.retrieval")


def _atom_ids_from_response(resp: dict[str, Any]) -> list[str]:
    items = resp.get("items") or resp.get("atoms") or resp.get("citations") or []
    out: list[str] = []
    for it in items:
        if isinstance(it, str):
            out.append(it)
        elif isinstance(it, dict):
            for key in ("atom_id", "id"):
                if key in it:
                    out.append(str(it[key]))
                    break
    return out


def score_task(task: GoldenTask, resp: dict[str, Any]) -> dict[str, Any]:
    cited = _atom_ids_from_response(resp)
    top10 = cited[:10]
    must_cite = set(task.expectations.get("must_cite_atom_ids") or [])
    must_not = set(task.expectations.get("must_not_cite_atom_ids") or [])

    if not top10:
        precision = 0.0
        recall = 0.0
    else:
        relevant = sum(1 for c in top10 if c in must_cite or not must_cite)
        precision = relevant / len(top10)
        recall = len(must_cite & set(cited)) / len(must_cite) if must_cite else 1.0

    bad_cites = [c for c in cited if c in must_not]
    return {
        "precision_at_10": precision,
        "recall": recall,
        "bad_cites": bad_cites,
        "passed": (
            precision >= float(task.expectations.get("min_precision_at_10", 0.0))
            and recall >= float(task.expectations.get("min_recall", 0.0))
            and not bad_cites
        ),
    }


async def run() -> dict[str, Any]:
    tasks = load_golden()
    results: list[dict[str, Any]] = []
    latencies: list[float] = []
    for t in tasks:
        try:
            resp, latency_ms = await call_strategy(t)
        except Exception as exc:
            log.warning("eval.dispatch_failed", task=t.id, error=str(exc))
            continue
        scored = score_task(t, resp)
        scored.update({"task_id": t.id, "bucket": t.bucket, "latency_ms": latency_ms})
        results.append(scored)
        latencies.append(latency_ms)

    summary = {
        "total": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "p50_ms": statistics.median(latencies) if latencies else None,
        "p95_ms": (
            statistics.quantiles(latencies, n=20)[18]
            if len(latencies) >= 20
            else max(latencies, default=None)
        ),
        "by_bucket": {},
    }
    for r in results:
        b = r["bucket"]
        summary["by_bucket"].setdefault(b, {"total": 0, "passed": 0})
        summary["by_bucket"][b]["total"] += 1
        summary["by_bucket"][b]["passed"] += int(r["passed"])

    report = {"summary": summary, "results": results}
    out = write_report("retrieval_eval", report)
    log.info("eval.retrieval.done", report=str(out), summary=summary)

    pushgw = os.getenv("PROM_PUSHGATEWAY")
    if pushgw:
        reg = CollectorRegistry()
        Gauge("brain_eval_pass_rate", "fraction passed", registry=reg).set(
            (summary["passed"] / summary["total"]) if summary["total"] else 0.0
        )
        Gauge("brain_eval_p95_ms", "p95 latency ms", registry=reg).set(
            summary["p95_ms"] or 0.0
        )
        push_to_gateway(pushgw, job="brain_eval_retrieval", registry=reg)

    return report


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
