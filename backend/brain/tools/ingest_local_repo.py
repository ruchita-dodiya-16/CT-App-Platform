"""Emit a synthetic pr_open for the local platform checkout into raw.git.

Walks Python files under backend/ and brain-related paths, then produces one
Kafka message so extractors + linkers materialize atoms in Neo4j.

Usage (from repo root, stack up):
  docker exec brain-api python /app/tools/ingest_local_repo.py
  # or host with REDPANDA_BOOTSTRAP=localhost:9092:
  python backend/brain/tools/ingest_local_repo.py
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

CHANGE_ID = os.getenv("INGEST_CHANGE_ID", f"chg_platform_{int(time.time())}")
ORG_ID = int(os.getenv("INGEST_ORG_ID", "1"))
REPO = os.getenv("INGEST_REPO", "local/platform")
ROOT = Path(os.getenv("INGEST_REPO_ROOT", "/repo")).resolve()
MAX_FILES = int(os.getenv("INGEST_MAX_FILES", "80"))
MAX_BYTES = int(os.getenv("INGEST_MAX_CONTENT_BYTES", "4096"))

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "volumes",
    ".cursor",
    "website",
    "dist",
    "build",
}


def _collect_files() -> list[dict[str, Any]]:
    if not ROOT.is_dir():
        raise SystemExit(f"INGEST_REPO_ROOT not found: {ROOT}")

    files: list[dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in sorted(filenames):
            if not name.endswith(".py"):
                continue
            path = Path(dirpath) / name
            rel = path.relative_to(ROOT).as_posix()
            if not rel.startswith("backend/"):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            files.append(
                {
                    "path": rel,
                    "filename": rel,
                    "status": "modified",
                    "content": text[:MAX_BYTES],
                }
            )
            if len(files) >= MAX_FILES:
                return files
    return files


def _evt(files: list[dict[str, Any]]) -> bytes:
    body = (
        f"Local ingest of {REPO} ({len(files)} files). "
        f"<!-- change-id: {CHANGE_ID} -->"
    )
    payload = {
        "kind": "pr_open",
        "org_id": ORG_ID,
        "change_id": CHANGE_ID,
        "repo": REPO,
        "provider": "local",
        "actor": "local-ingest",
        "event_time": int(time.time() * 1000),
        "files": files,
        "pull_request": {
            "number": 1,
            "title": f"Local platform ingest ({CHANGE_ID})",
            "body": body,
            "user": {"login": "local-dev"},
            "head": {"ref": CHANGE_ID, "sha": "local"},
            "base": {"ref": "main"},
        },
    }
    return json.dumps(payload).encode()


async def main_async() -> None:
    files = _collect_files()
    if not files:
        raise SystemExit(f"No Python files collected under {ROOT}")

    aiokafka = __import__("aiokafka")
    bootstrap = os.getenv("REDPANDA_BOOTSTRAP", "redpanda:9092")
    producer = aiokafka.AIOKafkaProducer(bootstrap_servers=bootstrap)
    await producer.start()
    try:
        await producer.send_and_wait("raw.git", _evt(files))
    finally:
        await producer.stop()

    print(
        json.dumps(
            {
                "ok": True,
                "change_id": CHANGE_ID,
                "repo": REPO,
                "files": len(files),
                "topic": "raw.git",
            }
        )
    )


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
