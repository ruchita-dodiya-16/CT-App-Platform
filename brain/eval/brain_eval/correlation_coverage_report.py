"""correlation_coverage_report — nightly cron computing change_id coverage.

Targets per V1 §8d.3 (accuracy chokepoint #1): change_id correlation ≥ 95%.

Coverage is computed across every atom emitted in the last 24h:
  coverage = |atoms with non-null change_id| / |atoms total|

Per atom_type breakdown is emitted as well.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

import structlog
from neo4j import AsyncGraphDatabase

from brain_eval._io import write_report

log = structlog.get_logger("brain.eval.coverage")


async def run() -> dict[str, Any]:
    uri = os.getenv("NEO4J_URI", "bolt://neo4j:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    pw = os.getenv("NEO4J_PASSWORD", "neo4jpw")
    driver = AsyncGraphDatabase.driver(uri, auth=(user, pw))

    overall_q = """
    MATCH (a)
    WHERE a.event_time >= datetime() - duration({hours:24})
    RETURN
      count(a) AS total,
      sum(CASE WHEN a.change_id IS NOT NULL THEN 1 ELSE 0 END) AS with_change_id
    """
    by_type_q = """
    MATCH (a)
    WHERE a.event_time >= datetime() - duration({hours:24})
    RETURN a.type AS type,
      count(a) AS total,
      sum(CASE WHEN a.change_id IS NOT NULL THEN 1 ELSE 0 END) AS with_change_id
    ORDER BY type
    """
    async with driver.session() as s:
        overall = (await (await s.run(overall_q)).single()) or {
            "total": 0,
            "with_change_id": 0,
        }
        by_type_recs = await (await s.run(by_type_q)).data()
    await driver.close()

    total = int(overall.get("total", 0))
    with_id = int(overall.get("with_change_id", 0))
    coverage = (with_id / total) if total else 0.0
    by_type = [
        {
            "type": r.get("type"),
            "total": int(r.get("total", 0)),
            "with_change_id": int(r.get("with_change_id", 0)),
            "coverage": (int(r.get("with_change_id", 0)) / int(r.get("total", 1)))
            if int(r.get("total", 0))
            else 0.0,
        }
        for r in by_type_recs
    ]
    summary = {
        "overall_coverage": coverage,
        "target": 0.95,
        "total_atoms_24h": total,
        "with_change_id_24h": with_id,
        "by_type": by_type,
    }
    out = write_report("correlation_coverage", summary)
    log.info("eval.coverage.done", report=str(out), coverage=coverage)
    return summary


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
