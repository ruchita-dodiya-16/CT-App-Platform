"""Unit tests for AutoFixSourceReader (VFS-primary source access layer).

Coverage:
  1. VFS read success → source_origin == "vfs"
  2. Repo-qualified path parsing (owner/repo/codebase/src/auth.ts)
  3. locations[].file is preferred when file_path is missing
  4. Batch prefetch deduplicates repeated files (one VFS read per unique file)
  5. VFS failure falls back to local/materialized read → source_origin == "materialized"
  6. Missing source (no VFS, no local) → returns None
  7. Cache hit: two calls for same file result in one VFS read
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

from project_analysis.Auto.source_reader import (
    AutoFixSourceContext,
    AutoFixSourceReader,
    _extract_snippet,
    _parse_line_range,
    parse_repo_qualified_path,
)


# ---------------------------------------------------------------------------
# parse_repo_qualified_path
# ---------------------------------------------------------------------------

def test_parse_repo_qualified_path_full():
    result = parse_repo_qualified_path("owner/repo/codebase/src/auth.ts")
    assert result == ("owner/repo", "src/auth.ts")


def test_parse_repo_qualified_path_deep():
    result = parse_repo_qualified_path("jash-CT/M1/codebase/packages/api/src/routes/auth.ts")
    assert result == ("jash-CT/M1", "packages/api/src/routes/auth.ts")


def test_parse_repo_qualified_path_no_marker():
    assert parse_repo_qualified_path("src/auth.ts") is None


def test_parse_repo_qualified_path_threat_model_style():
    result = parse_repo_qualified_path(
        "jash-CT/fixsmall/synthetic_tier_lab/vulnerable_lab.py"
    )
    assert result == ("jash-CT/fixsmall", "synthetic_tier_lab/vulnerable_lab.py")


def test_parse_repo_qualified_path_empty():
    assert parse_repo_qualified_path("") is None


def test_parse_repo_qualified_path_backslash_normalized():
    result = parse_repo_qualified_path("owner\\repo\\codebase\\src\\auth.ts")
    assert result == ("owner/repo", "src/auth.ts")


# ---------------------------------------------------------------------------
# _parse_line_range
# ---------------------------------------------------------------------------

def test_parse_line_range_single():
    assert _parse_line_range("18") == (18, 18)


def test_parse_line_range_range():
    assert _parse_line_range("18-24") == (18, 24)


def test_parse_line_range_empty():
    assert _parse_line_range("") == (None, None)


# ---------------------------------------------------------------------------
# _extract_snippet
# ---------------------------------------------------------------------------

def test_extract_snippet_basic():
    text = "\n".join(f"line {i}" for i in range(1, 31))
    snippet = _extract_snippet(text, 15, 15)
    assert "line 15" in snippet
    assert "line 5" in snippet  # context before
    assert "line 25" in snippet  # context after


def test_extract_snippet_no_lines():
    assert _extract_snippet("", None, None) == ""


# ---------------------------------------------------------------------------
# Test 1: VFS read success
# ---------------------------------------------------------------------------

def test_vfs_read_success(monkeypatch):
    """VFS read returns content → AutoFixSourceContext with source_origin='vfs'."""
    session = MagicMock()
    context = MagicMock()
    context.get_session.return_value = session

    async def _fake_read(_session, path):
        return f"content-of-{path}"

    svc = MagicMock()
    svc.read_file = AsyncMock(side_effect=_fake_read)

    finding = {
        "id": "f1",
        "locations": [{"file": "owner/repo/codebase/src/auth.ts", "lines": "10-12"}],
    }

    with patch("project_analysis.vfs_tools._get_context", return_value=context):
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc):
            reader = AutoFixSourceReader(project_id=1, org_id=None)
            ctx = reader.read_source_for_finding(finding)

    assert ctx is not None
    assert ctx.source_origin == "vfs"
    assert ctx.source_text == "content-of-src/auth.ts"
    assert ctx.repo_full_name == "owner/repo"
    assert ctx.path_inside_repo == "src/auth.ts"
    assert ctx.language == "typescript"
    assert ctx.start_line == 10
    assert ctx.end_line == 12
    assert ctx.snippet != ""


# ---------------------------------------------------------------------------
# Test 2: Repo-qualified path parsing through reader
# ---------------------------------------------------------------------------

def test_repo_qualified_path_resolves_correctly(monkeypatch):
    """owner/repo/codebase/src/auth.ts resolves to (owner/repo, src/auth.ts)."""
    session = MagicMock()
    context = MagicMock()
    context.get_session.return_value = session

    svc = MagicMock()
    svc.read_file = AsyncMock(return_value="export const x = 1;\n")

    with patch("project_analysis.vfs_tools._get_context", return_value=context):
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc):
            reader = AutoFixSourceReader(project_id=55)
            ctx = reader.read_file("jash-CT/M1", "packages/api/src/routes/auth.ts")

    assert ctx is not None
    assert ctx.repo_full_name == "jash-CT/M1"
    assert ctx.path_inside_repo == "packages/api/src/routes/auth.ts"
    assert ctx.finding_path_posix() == "jash-CT/M1/codebase/packages/api/src/routes/auth.ts"


# ---------------------------------------------------------------------------
# Test 3: locations[].file preferred over file_path
# ---------------------------------------------------------------------------

def test_locations_file_preferred_over_file_path(monkeypatch):
    """When file_path is missing, locations[0].file is used."""
    session = MagicMock()
    context = MagicMock()
    context.get_session.return_value = session

    svc = MagicMock()
    svc.read_file = AsyncMock(return_value="// source code\n")

    finding = {
        "id": "f2",
        # no file_path key
        "locations": [{"file": "owner/repo/codebase/lib/secret.js", "lines": "5"}],
    }

    with patch("project_analysis.vfs_tools._get_context", return_value=context):
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc):
            reader = AutoFixSourceReader(project_id=1)
            ctx = reader.read_source_for_finding(finding)

    assert ctx is not None
    assert ctx.path_inside_repo == "lib/secret.js"
    assert ctx.language == "javascript"


# ---------------------------------------------------------------------------
# Test 4: Batch prefetch deduplicates repeated files
# ---------------------------------------------------------------------------

def test_batch_prefetch_deduplicates(monkeypatch, tmp_path):
    """Two findings pointing to the same file result in one VFS read."""
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "org_workspace"))

    session = MagicMock()
    context = MagicMock()
    context.get_session.return_value = session

    read_calls: list[str] = []

    async def _fake_batch(_session, paths):
        read_calls.extend(paths)
        return {p: f"content-{p}" for p in paths}

    svc = MagicMock()
    svc.read_files_batch = AsyncMock(side_effect=_fake_batch)

    findings = [
        {"locations": [{"file": "owner/repo/codebase/src/a.py"}]},
        {"locations": [{"file": "owner/repo/codebase/src/a.py"}]},  # duplicate
        {"locations": [{"file": "owner/repo/codebase/src/b.py"}]},
    ]

    with patch("project_analysis.vfs_tools._get_context", return_value=context):
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc):
            reader = AutoFixSourceReader(project_id=1)
            result = reader.batch_prefetch(findings)

    # Only 2 unique files fetched
    assert len(read_calls) == 2
    assert set(read_calls) == {"src/a.py", "src/b.py"}
    # Both files in result
    assert ("owner/repo", "src/a.py") in result
    assert ("owner/repo", "src/b.py") in result


# ---------------------------------------------------------------------------
# Test 5: VFS failure falls back to local/materialized
# ---------------------------------------------------------------------------

def test_vfs_failure_falls_back_to_local(tmp_path, monkeypatch):
    """When VFS raises, reader falls back to on-disk materialized path."""
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "org_workspace"))

    # Write a file in the canonical workspace location
    project_id = 99
    repo = "owner/repo"
    inner = "src/auth.ts"
    from project_analysis.Auto.vfs_source_materializer import workspace_path_for_repo_file

    dest = workspace_path_for_repo_file(project_id, repo, inner)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("export const auth = 1;\n", encoding="utf-8")

    # VFS raises
    session = MagicMock()
    context = MagicMock()
    context.get_session.return_value = session

    svc = MagicMock()
    svc.read_file = AsyncMock(side_effect=FileNotFoundError("not found in VFS tree"))

    finding = {
        "id": "f3",
        "locations": [{"file": "owner/repo/codebase/src/auth.ts"}],
    }

    with patch("project_analysis.vfs_tools._get_context", return_value=context):
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc):
            reader = AutoFixSourceReader(project_id=project_id)
            ctx = reader.read_source_for_finding(finding)

    assert ctx is not None
    assert ctx.source_origin == "materialized"
    assert "auth = 1" in ctx.source_text


# ---------------------------------------------------------------------------
# Test 6: Missing source returns None
# ---------------------------------------------------------------------------

def test_missing_source_returns_none(monkeypatch):
    """No VFS, no local file → returns None."""
    # No VFS context
    with patch("project_analysis.vfs_tools._get_context", return_value=None):
        reader = AutoFixSourceReader(project_id=1)
        ctx = reader.read_source_for_finding({
            "id": "f4",
            "locations": [{"file": "owner/repo/codebase/src/missing.py"}],
        })

    assert ctx is None


def test_missing_source_no_hints_returns_none():
    """Finding with no path hints returns None immediately."""
    reader = AutoFixSourceReader(project_id=1)
    ctx = reader.read_source_for_finding({"id": "f5"})
    assert ctx is None


# ---------------------------------------------------------------------------
# Test 7: Cache hit — second call reuses cached result
# ---------------------------------------------------------------------------

def test_cache_hit_avoids_duplicate_vfs_read(monkeypatch):
    """Two read_source_for_finding calls for the same file make only one VFS read."""
    session = MagicMock()
    context = MagicMock()
    context.get_session.return_value = session

    call_count = {"n": 0}

    async def _fake_read(_session, path):
        call_count["n"] += 1
        return "cached content"

    svc = MagicMock()
    svc.read_file = AsyncMock(side_effect=_fake_read)

    finding = {"id": "f6", "locations": [{"file": "owner/repo/codebase/src/auth.ts"}]}

    with patch("project_analysis.vfs_tools._get_context", return_value=context):
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc):
            reader = AutoFixSourceReader(project_id=1)
            ctx1 = reader.read_source_for_finding(finding)
            ctx2 = reader.read_source_for_finding(finding)

    assert ctx1 is not None
    assert ctx2 is not None
    assert ctx1.source_text == ctx2.source_text
    # VFS read_file was called only once (cache hit on second call)
    assert call_count["n"] == 1


# ---------------------------------------------------------------------------
# Test: ensure_on_disk writes temp file for VFS-sourced context
# ---------------------------------------------------------------------------

def test_ensure_on_disk_writes_temp_file(monkeypatch):
    """ensure_on_disk creates a temp file when source came from VFS (no local copy)."""
    session = MagicMock()
    context = MagicMock()
    context.get_session.return_value = session

    svc = MagicMock()
    svc.read_file = AsyncMock(return_value="export const x = 1;\n")

    finding = {"id": "f7", "locations": [{"file": "owner/repo/codebase/src/auth.ts"}]}

    with patch("project_analysis.vfs_tools._get_context", return_value=context):
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc):
            reader = AutoFixSourceReader(project_id=1)
            ctx = reader.read_source_for_finding(finding)

    assert ctx is not None
    assert ctx.source_origin == "vfs"

    disk_path = reader.ensure_on_disk(ctx)
    assert disk_path.is_file()
    assert disk_path.name == "auth.ts"
    assert disk_path.read_text(encoding="utf-8") == "export const x = 1;\n"


# ---------------------------------------------------------------------------
# Test: AutoFixSourceContext helpers
# ---------------------------------------------------------------------------

def test_source_context_path_helpers():
    ctx = AutoFixSourceContext(
        repo_full_name="jash-CT/M1",
        path_inside_repo="packages/api/src/routes/auth.ts",
        normalized_finding_path="jash-CT/M1/codebase/packages/api/src/routes/auth.ts",
        source_text="",
        language="typescript",
    )
    assert ctx.repo_relative_posix() == "packages/api/src/routes/auth.ts"
    assert ctx.finding_path_posix() == "jash-CT/M1/codebase/packages/api/src/routes/auth.ts"
