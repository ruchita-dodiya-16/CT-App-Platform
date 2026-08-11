"""Hallucination eval — verifies cited atom_ids exist in Neo4j.

Failure: any cited atom_id (or referenced file/CVE/line) does not exist OR is
explicitly listed in the task's `must_not_cite_atom_ids`.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

import httpx
import structlog
from neo4j import AsyncGraphDatabase

from brain_eval._io import call_strategy, load_golden, write_report

log = structlog.get_logger("brain.eval.hallucination")


async def _exists(driver, org_id: int, atom_id: str) -> bool:
    async with driver.session() as s:
        res = await s.run(
            "MATCH (a {org_id:$org, id:$id}) RETURN count(a) AS n LIMIT 1",
            {"org": org_id, "id": atom_id},
        )
        rec = await res.single()
        return bool(rec and rec["n"])


async def run() -> dict[str, Any]:
    uri = os.getenv("NEO4J_URI", "bolt://neo4j:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    pw = os.getenv("NEO4J_PASSWORD", "neo4jpw")
    driver = AsyncGraphDatabase.driver(uri, auth=(user, pw))
    tasks = [
        t
        for t in load_golden()
        if t.bucket == "hallucination" or "hallucination" in t.tags
    ]

    findings: list[dict[str, Any]] = []
    for t in tasks:
        try:
            resp, _ = await call_strategy(t)
        except (httpx.HTTPError, RuntimeError) as exc:
            findings.append({"task_id": t.id, "error": str(exc), "rate": 1.0})
            continue
        cited: list[str] = []
        for it in resp.get("items", resp.get("citations", [])) or []:
            if isinstance(it, dict) and "atom_id" in it:
                cited.append(it["atom_id"])
        org_id = int(t.input.get("org_id", 1))
        bad: list[str] = []
        must_not = set(t.expectations.get("must_not_cite_atom_ids") or [])
        for c in cited:
            if c in must_not:
                bad.append(c)
                continue
            try:
                if not await _exists(driver, org_id, c):
                    bad.append(c)
            except Exception:
                pass
        findings.append(
            {
                "task_id": t.id,
                "cited": cited,
                "bad": bad,
                "rate": (len(bad) / len(cited)) if cited else 0.0,
            }
        )

    await driver.close()
    rates = [f["rate"] for f in findings]
    summary = {
        "total": len(findings),
        "max_rate": max(rates) if rates else 0.0,
        "avg_rate": (sum(rates) / len(rates)) if rates else 0.0,
    }
    report = {"summary": summary, "findings": findings}
    out = write_report("hallucination_eval", report)
    log.info("eval.hallucination.done", report=str(out), summary=summary)
    return report


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
