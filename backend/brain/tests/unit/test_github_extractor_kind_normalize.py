"""GitHub plugin emits ``pull_request.<action>`` kinds; extractor must normalize."""

from __future__ import annotations

import asyncio

import pytest


def test_normalize_maps_opened_and_edited_to_pr_open() -> None:
    pytest.importorskip("extractors.github_extractor.extractor")
    from extractors.github_extractor.extractor import _normalize_github_kind

    raw_pr = {"pull_request": {"number": 1, "title": "t"}}
    assert _normalize_github_kind("pull_request.opened", raw_pr) == "pr_open"
    assert _normalize_github_kind("pull_request.edited", raw_pr) == "pr_open"
    assert _normalize_github_kind("pull_request.synchronize", raw_pr) == "pr_open"

    assert _normalize_github_kind("pull_request.closed", raw_pr) == "pull_request_closed"

    rev = {"review": {"id": 1}, "pull_request": {"number": 1}}
    assert _normalize_github_kind("pull_request.submitted", rev) == "pr_review"

    assert _normalize_github_kind("pr_open", raw_pr) == "pr_open"


def test_change_id_from_pr_coerces_bytes_body() -> None:
    pytest.importorskip("extractors.github_extractor.extractor")
    from extractors.github_extractor.extractor import _change_id_from_pr

    cid, conf = _change_id_from_pr(
        {
            "pull_request": {
                "body": b"<!-- change-id: chg_frombytes123 -->",
                "head": {"ref": "main"},
            }
        }
    )
    assert cid == "chg_frombytes123"
    assert conf == 1.0


def test_github_extractor_falls_back_to_deterministic_change_id() -> None:
    pytest.importorskip("extractors.github_extractor.extractor")
    from extractors._framework.base import ExtractorContext
    from extractors.github_extractor.extractor import GitHubExtractor

    extractor = GitHubExtractor()
    raw = {
        "kind": "pull_request.opened",
        "org_id": 1,
        "repo": "Acme/Repo",
        "pull_request": {
            "number": 42,
            "title": "Add deterministic ids",
            "head": {"ref": "feature/prs", "sha": "ABC123"},
        },
    }
    ctx1 = ExtractorContext(request_id="req-1", org_id=1)
    ctx2 = ExtractorContext(request_id="req-2", org_id=1)

    result1 = asyncio.run(extractor.parse(raw, ctx1))
    result2 = asyncio.run(extractor.parse(raw, ctx2))

    assert ctx1.change_id is not None
    assert ctx1.change_id == ctx2.change_id
    assert result1.atoms[0]["change_id"] == ctx1.change_id
    assert result2.atoms[0]["change_id"] == ctx2.change_id
