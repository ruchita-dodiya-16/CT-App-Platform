"""GitHub plugin emits ``pull_request.<action>`` kinds; extractor must normalize."""

from __future__ import annotations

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
