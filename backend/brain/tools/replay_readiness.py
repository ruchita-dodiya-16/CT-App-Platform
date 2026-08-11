"""Deterministic readiness replay tool."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from linkers.readiness_scorer import compute_for_change


@dataclass(frozen=True)
class ReplayMismatch:
    change_id: str
    snapshot_atom_id: str
    expected_bytes: bytes
    actual_bytes: bytes


async def main(
    *,
    org_id: int,
    since: str,
    until: str,
    weights_version: str | None = None,
    fixture_dir: str | None = None,
    report: str | None = None,
    weights_loader: Callable[[int], tuple[dict[str, float], str]] | None = None,
    now_fn: Callable[[], datetime] | None = None,
    neo_client: Any | None = None,
    pg_client: Any | None = None,
) -> int:
    _ = pg_client
    _ = datetime.fromisoformat(since.replace("Z", "+00:00")).astimezone(UTC)
    _ = datetime.fromisoformat(until.replace("Z", "+00:00")).astimezone(UTC)
    fixture = Path(fixture_dir or "backend/brain/tests/fixtures/golden_500")
    if not fixture.exists():
        return 3
    mismatches: list[dict[str, Any]] = []
    for item in fixture.glob("*.json"):
        payload = json.loads(item.read_text(encoding="utf-8"))
        change_id = str(payload["change_id"])
        result = await compute_for_change(
            change_id,
            org_id,
            weights_version=weights_version,
            weights_loader=weights_loader,
            now_fn=now_fn,
            neo_client=neo_client,
        )
        expected = struct.pack(">d", float(payload["score_unit"]))
        actual = struct.pack(">d", float(result.score_unit))
        if expected != actual:
            mismatches.append(
                {
                    "change_id": change_id,
                    "snapshot_atom_id": payload.get("snapshot_atom_id"),
                    "expected_bytes": expected.hex(),
                    "actual_bytes": actual.hex(),
                }
            )
    body = {"mismatches": mismatches, "count": len(mismatches)}
    if report:
        Path(report).write_text(json.dumps(body, indent=2), encoding="utf-8")
    if mismatches:
        print(mismatches)
        return 2
    return 0
