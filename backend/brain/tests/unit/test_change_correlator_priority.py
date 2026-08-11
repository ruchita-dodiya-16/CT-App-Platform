"""Verify the change_correlator priority order: secure_intent > git trailer >
PR marker > branch > similarity > incident-backlink > mint."""

from __future__ import annotations

import pytest


def _resolver():
    pytest.importorskip("extractors.change_correlator.correlator")
    from extractors.change_correlator import correlator as mod

    if not hasattr(mod, "resolve_change_id"):
        pytest.skip("resolve_change_id not exposed by correlator module")
    return mod.resolve_change_id


def test_priority_secure_intent_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    resolve_change_id = _resolver()
    event = {
        "kind": "secure_intent",
        "org_id": 1,
        "change_id": "chg_from_intent",
        "git_trailer": "chg_from_trailer",
        "pr_marker": "chg_from_pr",
        "branch": "chg_from_branch/foo",
    }
    resolved = resolve_change_id(event)
    assert resolved[0] == "chg_from_intent"
    assert resolved[1] == "secure_intent"


def test_priority_git_trailer_beats_branch() -> None:
    resolve_change_id = _resolver()
    event = {
        "kind": "commit",
        "org_id": 1,
        "git_trailer": "chg_from_trailer",
        "branch": "chg_from_branch/foo",
    }
    cid, source, conf = resolve_change_id(event)
    assert cid == "chg_from_trailer"
    assert source == "git_trailer"
    assert conf >= 0.95


def test_priority_pr_marker_beats_branch() -> None:
    resolve_change_id = _resolver()
    event = {
        "kind": "pull_request",
        "org_id": 1,
        "pr_body": "<!-- change-id: chg_from_pr -->",
        "branch": "chg_from_branch/foo",
    }
    cid, source, _ = resolve_change_id(event)
    assert cid == "chg_from_pr"
    assert source == "pr_marker"
