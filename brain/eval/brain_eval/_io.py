"""Shared I/O helpers for the eval harness."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import structlog

log = structlog.get_logger("brain.eval")

_PKG_ROOT = Path(__file__).resolve().parent.parent
GOLDEN_DIR = _PKG_ROOT / "golden_set"
REPORTS_DIR = _PKG_ROOT / "reports"
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

STRATEGY_ENDPOINTS: dict[str, tuple[str, str]] = {
    "pr_review": ("assembler", "/v1/context"),
    "ide_guidance": ("assembler", "/v1/context"),
    "phase3_drift": ("assembler", "/v1/context"),
    "governance": ("assembler", "/v1/context"),
    "slack_qa": ("assembler", "/v1/context"),
    "change_view": ("api", "/v1/changes/{change_id}/timeline"),
    "agent_verify": ("api", "/v1/changes/{change_id}/verify"),
}


@dataclass
class GoldenTask:
    id: str
    bucket: str
    strategy: str
    input: dict[str, Any]
    expectations: dict[str, Any]
    tags: list[str] = field(default_factory=list)


def load_golden() -> list[GoldenTask]:
    tasks: list[GoldenTask] = []
    for path in sorted(GOLDEN_DIR.rglob("*.json")):
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            log.warning("golden.parse_failed", path=str(path), error=str(exc))
            continue
        if "id" not in data or "bucket" not in data:
            continue
        tasks.append(
            GoldenTask(
                id=data["id"],
                bucket=data["bucket"],
                strategy=data.get("strategy", "ide_guidance"),
                input=data.get("input", {}),
                expectations=data.get("expectations", {}),
                tags=list(data.get("tags", [])),
            )
        )
    return tasks


def base_urls() -> tuple[str, str]:
    api = os.environ.get("BRAIN_API_URL", "http://brain-api:8000").rstrip("/")
    asm = os.environ.get("BRAIN_ASSEMBLER_URL", "http://brain-assembler:8001").rstrip(
        "/"
    )
    return api, asm


async def call_strategy(
    task: GoldenTask, *, jwt: str | None = None
) -> tuple[dict[str, Any], float]:
    """Dispatch a task to the right service. Returns (response_json, latency_ms)."""
    api, asm = base_urls()
    target, path = STRATEGY_ENDPOINTS[task.strategy]
    base = api if target == "api" else asm
    body: dict[str, Any] = {"strategy": task.strategy, **task.input}
    method = "POST"
    if "{change_id}" in path:
        path = path.format(change_id=task.input.get("change_id", "missing"))
    if path.endswith("/timeline"):
        method = "GET"
        body = {}
    if path.endswith("/verify"):
        method = "POST"
        body = {k: v for k, v in task.input.items() if k != "change_id"}

    headers: dict[str, str] = {}
    if jwt:
        headers["Authorization"] = f"Bearer {jwt}"
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=10.0) as client:
        if method == "GET":
            r = await client.get(
                f"{base}{path}",
                headers=headers,
                params={"org_id": task.input.get("org_id")},
            )
        else:
            r = await client.post(f"{base}{path}", json=body, headers=headers)
    elapsed = (time.perf_counter() - started) * 1000
    try:
        return r.json(), elapsed
    except Exception:
        return {"_status": r.status_code, "_text": r.text[:512]}, elapsed


def write_report(name: str, payload: dict[str, Any]) -> Path:
    out = REPORTS_DIR / f"{int(time.time())}_{name}.json"
    out.write_text(json.dumps(payload, indent=2, sort_keys=True))
    return out
