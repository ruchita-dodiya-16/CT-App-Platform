"""seed_demo_change — emits a complete `chg_8a2f` demo Change end-to-end.

Sequence:
  1. raw.ide  → secure_intent (mints chg_8a2f)
  2. raw.git  → pr_open with `<!-- change-id: chg_8a2f -->`
  3. raw.git  → pr_review (alice approves)
  4. raw.git  → pr_merge
  5. raw.runtime → 1 successful CI run
  6. raw.intel → 1 CVE that the change INTRODUCES_RISK against
  7. atoms.feedback → 1 correct verdict from a Slack reaction

After running, ``GET /v1/changes/chg_8a2f/timeline`` should return all 7 events
plus the readiness tile.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

import structlog

log = structlog.get_logger("brain.tools.seed_demo")

CHANGE_ID = "chg_8a2f"
ORG_ID = 1


def _evt(kind: str, **extra: Any) -> bytes:
    base = {
        "kind": kind,
        "org_id": ORG_ID,
        "change_id": CHANGE_ID,
        "event_time": int(time.time() * 1000),
    }
    base.update(extra)
    return json.dumps(base).encode()


async def main_async() -> None:
    aiokafka = __import__("aiokafka")
    bootstrap = os.getenv("REDPANDA_BOOTSTRAP", "localhost:9092")
    producer = aiokafka.AIOKafkaProducer(bootstrap_servers=bootstrap)
    await producer.start()
    try:
        await producer.send_and_wait(
            "raw.ide",
            _evt(
                "secure_intent",
                task="Add CSRF protection to /reset-password endpoint",
                files_touched=["backend/api/v1/routes/auth.py"],
                agent={"kind": "cursor", "version": "claude-4.6"},
            ),
        )
        await producer.send_and_wait(
            "raw.git",
            _evt(
                "pr_open",
                repo="demo/auth",
                pr_id="demo/auth#42",
                branch=f"{CHANGE_ID}/csrf-fix",
                files=["backend/api/v1/routes/auth.py"],
                author="alice",
                body=f"<!-- change-id: {CHANGE_ID} --> Add CSRF token verification.",
                pull_request={
                    "number": 42,
                    "title": "Add CSRF token verification",
                    "body": f"<!-- change-id: {CHANGE_ID} --> Add CSRF token verification.",
                    "user": {"login": "alice"},
                },
            ),
        )
        await producer.send_and_wait(
            "raw.git",
            _evt(
                "pr_review",
                repo="demo/auth",
                pr_id="demo/auth#42",
                reviewer="bob",
                verdict="approved",
                review={"id": 9001, "state": "APPROVED", "user": {"login": "bob"}},
                pull_request={"number": 42},
            ),
        )
        await producer.send_and_wait(
            "raw.git",
            _evt(
                "pr_merge",
                repo="demo/auth",
                pr_id="demo/auth#42",
                merged_by="alice",
                merge_commit="deadbeef",
                pull_request={
                    "number": 42,
                    "title": "Add CSRF token verification",
                    "merged": True,
                    "merged_by": {"login": "alice"},
                    "merge_commit_sha": "deadbeef",
                    "base": {"ref": "main"},
                },
            ),
        )
        await producer.send_and_wait(
            "raw.runtime",
            _evt("ci_run", pipeline="ci.yml", status="success", duration_ms=42000),
        )
        await producer.send_and_wait(
            "raw.intel",
            _evt(
                "cve",
                cve_id="CVE-2024-99999",
                affected=["backend/api/v1/routes/auth.py"],
                cvss=6.5,
                ghsa="GHSA-xxxx-yyyy-zzzz",
            ),
        )
        await producer.send_and_wait(
            "atoms.feedback",
            _evt(
                "feedback",
                target_atom_id=f"intent:secure_intent_{CHANGE_ID[-4:]}",
                verdict="correct",
                predicted_confidence=0.85,
                observed_correctness=1.0,
                source="slack:reaction:white_check_mark",
            ),
        )
        log.info("seed_demo.complete", change_id=CHANGE_ID)
    finally:
        await producer.stop()


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
