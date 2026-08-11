"""Regression: when the platform passes a deterministic change_id in the raw
relay payload, change_correlator MUST emit the change atom with that id (and
not mint a fresh ULID).

If this guard regresses, github_extractor will stamp decision/review atoms
with the platform's `chg_pr_*` id while change_correlator silently creates a
ULID atom — the two never link, change_edge_linker can't find change metadata,
and `readiness_timeseries.project_id` / `pr_number` land NULL. The empty
Readiness UI on the platform was caused by exactly that mismatch.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest

pytest.importorskip("extractors.change_correlator.correlator")

from extractors._framework.base import ExtractorContext  # noqa: E402
from extractors.change_correlator.correlator import ChangeCorrelator  # noqa: E402


def _ctx(*, change_id: str | None = None) -> ExtractorContext:
    return ExtractorContext(
        request_id="t:0:0",
        org_id=1,
        change_id=change_id,
    )


def _pr_raw(*, change_id: str | None) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "kind": "pull_request.submitted",
        "source": "github",
        "org_id": 1,
        "project_id": 1,
        "repo_full_name": "yashshah-ct/user-service",
        "pr_number": 7,
        "head_sha": "29d5d762d19eccd671851fbe52fe76540e590511",
        "branch": "fix/security",
        "pull_request": {"number": 7, "title": "Enhance Docker and environment configuration"},
        "event_time": "2026-05-23T15:10:33+00:00",
    }
    if change_id:
        raw["change_id"] = change_id
    return raw


@pytest.mark.asyncio
async def test_platform_propagated_change_id_overrides_minting() -> None:
    """A platform-blessed `chg_pr_*` change_id in raw must become the atom id."""
    correlator = ChangeCorrelator()
    correlator._writer = AsyncMock()
    propagated = "chg_pr_8543135e4f3c0101cda1"
    result = await correlator.parse(_pr_raw(change_id=propagated), _ctx(change_id=propagated))

    change_atoms = [a for a in result.atoms if a.get("type") == "change"]
    assert change_atoms, "correlator must emit a change atom for PR events"
    assert change_atoms[0]["id"] == propagated, (
        f"propagated change_id must be honored, got {change_atoms[0]['id']!r}"
    )
    assert change_atoms[0].get("payload", {}).get("origin") == "propagated"
    assert result.extras.get("change_id") == propagated


@pytest.mark.asyncio
async def test_change_atom_carries_project_id_and_pr_number() -> None:
    """The fields needed by change_edge_linker._persist_timeseries must land."""
    correlator = ChangeCorrelator()
    correlator._writer = AsyncMock()
    result = await correlator.parse(
        _pr_raw(change_id="chg_pr_8543135e4f3c0101cda1"),
        _ctx(change_id="chg_pr_8543135e4f3c0101cda1"),
    )
    change_atoms = [a for a in result.atoms if a.get("type") == "change"]
    payload = change_atoms[0]["payload"]
    assert payload["project_id"] == 1
    assert payload["pr_number"] == 7
    assert payload["repo_full_name"] == "yashshah-ct/user-service"


@pytest.mark.asyncio
async def test_no_propagated_id_falls_through_to_deterministic() -> None:
    """When platform omits change_id, brain must still derive a stable one
    from (org, repo, pr_number) — not a fresh ULID."""
    correlator = ChangeCorrelator()
    correlator._writer = AsyncMock()
    raw = _pr_raw(change_id=None)
    result = await correlator.parse(raw, _ctx(change_id=None))
    change_atoms = [a for a in result.atoms if a.get("type") == "change"]
    assert change_atoms, "correlator must emit a change atom"
    cid = change_atoms[0]["id"]
    assert cid.startswith("chg_pr_"), f"expected deterministic id, got {cid!r}"
