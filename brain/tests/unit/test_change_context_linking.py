from __future__ import annotations

import asyncio
import sys
from pathlib import Path


def test_pr_change_payload_keeps_repo_and_pr_metadata() -> None:
    from extractors.change_correlator.correlator import _pr_payload

    payload = _pr_payload(
        {
            "repository": {"full_name": "acme/api"},
            "pull_request": {
                "number": 4,
                "html_url": "https://github.com/acme/api/pull/4",
                "head": {"ref": "fix/auth", "sha": "abc123"},
                "base": {"ref": "main"},
            },
            "files": [{"path": "backend/auth.py"}],
        }
    )

    assert payload["repo"] == "acme/api"
    assert payload["pr_number"] == 4
    assert payload["pr_url"] == "https://github.com/acme/api/pull/4"
    assert payload["head_ref"] == "fix/auth"
    assert payload["head_sha"] == "abc123"
    assert payload["base_ref"] == "main"
    assert payload["affected_paths"] == ["backend/auth.py"]


def test_discussion_resolves_all_change_references(monkeypatch) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "linkers"))
    from linkers import change_edge_linker as mod

    class FakeNeo:
        async def run(self, cypher, params):  # type: ignore[no-untyped-def]
            assert params["refs"] == [{"repo": "acme/api", "pr_number": 4}]
            return [{"change_id": "chg_from_pr_url"}]

    monkeypatch.setattr(mod, "neo", FakeNeo())
    linker = object.__new__(mod.ChangeEdgeLinker)

    ids = asyncio.run(
        linker._resolve_change_ids(
            {
                "id": "disc_1",
                "org_id": 1,
                "type": "discussion",
                "change_id": "chg_primary",
                "payload": {
                    "related_change_ids": ["chg_related"],
                    "reference_matches": [{"change_id": "chg_match"}],
                    "extracted_refs": {
                        "pr_urls": [{"repo": "acme/api", "pr_number": "4"}]
                    },
                },
            },
            1,
        )
    )

    assert ids == ["chg_primary", "chg_related", "chg_match", "chg_from_pr_url"]
