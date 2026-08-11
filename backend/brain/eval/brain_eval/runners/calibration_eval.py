"""Calibration eval — compute Expected Calibration Error (ECE) per atom_type.

Pulls (predicted_confidence, observed_correctness) pairs from the feedback
table in postgres-brain and computes ECE with 10 equal-width bins. Target
per V1 §8d: ECE < 0.05.
"""

from __future__ import annotations

import asyncio
import os
from collections import defaultdict
from typing import Any

import asyncpg
import structlog

from brain_eval._io import write_report

log = structlog.get_logger("brain.eval.calibration")


def _ece(pairs: list[tuple[float, float]], bins: int = 10) -> float:
    if not pairs:
        return 0.0
    buckets: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for conf, obs in pairs:
        idx = min(bins - 1, max(0, int(conf * bins)))
        buckets[idx].append((conf, obs))
    n = len(pairs)
    ece = 0.0
    for items in buckets.values():
        if not items:
            continue
        avg_conf = sum(c for c, _ in items) / len(items)
        avg_obs = sum(o for _, o in items) / len(items)
        ece += (len(items) / n) * abs(avg_conf - avg_obs)
    return ece


async def run() -> dict[str, Any]:
    dsn = os.getenv(
        "BRAIN_PG_DSN", "postgresql://brain:brainpw@postgres-brain:5432/brain"
    )
    conn = await asyncpg.connect(dsn)
    rows = await conn.fetch(
        """
        SELECT atom_type, target_atom_type, predicted_confidence, observed_correctness
        FROM feedback
        WHERE predicted_confidence IS NOT NULL
          AND observed_correctness IS NOT NULL
          AND created_at > now() - interval '30 days'
        """
    )
    await conn.close()

    by_type: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for r in rows:
        t = r["target_atom_type"] or r["atom_type"] or "unknown"
        by_type[t].append(
            (float(r["predicted_confidence"]), float(r["observed_correctness"]))
        )

    summary = {t: {"n": len(p), "ece": _ece(p)} for t, p in by_type.items()}
    report = {"summary": summary, "target": 0.05}
    out = write_report("calibration_eval", report)
    log.info("eval.calibration.done", report=str(out), summary=summary)
    return report


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
