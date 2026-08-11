"""Tests for VFS → AutoFix source materialization."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from project_analysis.Auto.vfs_source_materializer import (
    collect_materialization_targets,
    materialize_findings_sources,
    parse_repo_qualified_path,
    workspace_path_for_repo_file,
)


def test_parse_repo_qualified_path() -> None:
    assert parse_repo_qualified_path(
        "jash-CT/M1/codebase/packages/api/src/routes/auth.ts"
    ) == ("jash-CT/M1", "packages/api/src/routes/auth.ts")
    assert parse_repo_qualified_path(
        "jash-CT/fixsmall/synthetic_tier_lab/vulnerable_lab.py"
    ) == ("jash-CT/fixsmall", "synthetic_tier_lab/vulnerable_lab.py")
    assert parse_repo_qualified_path("src/auth.ts") is None
    assert parse_repo_qualified_path("no-codebase-marker.ts") is None
    assert parse_repo_qualified_path("") is None


def test_collect_materialization_targets_deduplicates() -> None:
    findings = [
        {
            "file_path": "org/repo/codebase/src/a.py",
            "locations": [{"file": "org/repo/codebase/src/a.py", "lines": "1-1"}],
        },
        {
            "locations": [{"file": "org/repo/codebase/src/b.py", "lines": "2-2"}],
        },
    ]
    targets = collect_materialization_targets(findings)
    assert targets == {"org/repo": {"src/a.py", "src/b.py"}}


def test_workspace_path_for_repo_file() -> None:
    path = workspace_path_for_repo_file(55, "jash-CT/M1", "packages/api/src/routes/auth.ts", org_id=1)
    assert path.as_posix().endswith("project_workspace/55/repos/jash-CT/M1/codebase/packages/api/src/routes/auth.ts")


@pytest.mark.asyncio
async def test_materialize_findings_sources_writes_files(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "organization_workspace"))

    session = MagicMock()
    context = MagicMock()
    context.get_session.return_value = session

    async def _fake_batch(_session, paths):
        return {p: f"content-for-{p}" for p in paths}

    svc = MagicMock()
    svc.read_files_batch = AsyncMock(side_effect=_fake_batch)

    findings = [
        {
            "locations": [
                {"file": "jash-CT/M1/codebase/packages/api/src/routes/auth.ts", "lines": "18-18"},
            ],
        },
    ]

    with patch("project_analysis.vfs_tools._get_context", return_value=context):
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc):
            summary = await materialize_findings_sources(55, findings, org_id=1)

    assert summary["materialized"] == 1
    dest = workspace_path_for_repo_file(
        55, "jash-CT/M1", "packages/api/src/routes/auth.ts", org_id=1
    )
    assert dest.is_file()
    assert dest.read_text(encoding="utf-8") == "content-for-packages/api/src/routes/auth.ts"


@pytest.mark.asyncio
async def test_materialize_skips_when_no_vfs_context() -> None:
    findings = [{"locations": [{"file": "org/repo/codebase/a.py"}]}]
    with patch("project_analysis.vfs_tools._get_context", return_value=None):
        summary = await materialize_findings_sources(1, findings)
    assert summary["vfs_available"] is False
    assert summary["materialized"] == 0
