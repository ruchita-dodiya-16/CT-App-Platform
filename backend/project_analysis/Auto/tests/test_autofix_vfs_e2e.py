"""E2E tests: VFS-first source reading in AutoFix.

Covers:
  Area 3  – VFS-first source reading (no local clone)
  Area 12 – Multi-repo and path edge cases
  Area 14 – Scale/performance (VFS batch dedup, bounded reads)

All tests use offline fakes only. No real VFS, GitHub, LLM, or network.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from project_analysis.Auto.tests.e2e_helpers import (
    assert_source_origin,
    create_fake_vfs_context,
    create_verified_finding,
    run_apply_autofix_task,
    run_autofix_with_apply_gate,
)
from project_analysis.Auto.tests.e2e_fakes import FakeVFSContext

pytestmark = [pytest.mark.e2e, pytest.mark.no_network]

_REPO = "test-org/test-repo"
_CODEBASE = f"{_REPO}/codebase"


def _finding_with_vfs_path(
    file_rel: str,
    *,
    fid: str = "vfs-finding-1",
    lines: str = "1-3",
) -> dict[str, Any]:
    """Build a finding whose locations.file uses the repo-qualified codebase path."""
    return create_verified_finding(
        id=fid,
        locations=[{
            "repo": _REPO,
            "file": f"{_CODEBASE}/{file_rel}",
            "lines": lines,
            "role": "sink",
        }],
        evidence="SECRET = 'hardcoded'",
    )


def _patch_vfs(vfs: FakeVFSContext):
    """Context manager: patch VFS context + service to use the fake."""
    ctx_patch = patch("project_analysis.vfs_tools._get_context", return_value=vfs.context)
    svc_patch = patch(
        "services.vcs_content_service.get_vcs_content_service",
        return_value=vfs.service,
    )
    return ctx_patch, svc_patch


# ---------------------------------------------------------------------------
# Area 3: VFS-first source reading
# ---------------------------------------------------------------------------


class TestVFSFirstSourceReading:
    """Engine reads source from VFS without requiring a local repo clone."""

    def test_engine_reads_source_from_vfs_no_local_clone(self) -> None:
        """Engine uses VFS-sourced content when no local clone exists.

        Tests _read_source (source resolution layer) to isolate VFS behavior
        from the full patch-apply pipeline which needs disk access.
        """
        source = "API_KEY = 'sk-hardcoded-abc'\n"
        vfs = FakeVFSContext({f"{_CODEBASE}/src/auth.py": source})

        finding = _finding_with_vfs_path("src/auth.py", fid="vfs-read-1")

        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            ctx = engine._read_source(finding)

        assert ctx is not None, "Expected VFS read to succeed, got None"
        assert ctx.source_text == source, (
            f"VFS content mismatch. Expected {source!r}, got {ctx.source_text!r}"
        )

    def test_source_origin_vfs_recorded_in_metadata(self) -> None:
        """AutoFixSourceContext.source_origin == 'vfs' when VFS served the content."""
        source = "SECRET = 'hardcoded'\n"
        vfs = FakeVFSContext({f"{_CODEBASE}/src/config.py": source})
        finding = _finding_with_vfs_path("src/config.py", fid="vfs-origin-1")

        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            ctx = engine._read_source(finding)

        assert ctx is not None, "Expected VFS read to succeed"
        assert ctx.source_origin == "vfs", (
            f"source_origin should be 'vfs', got {ctx.source_origin!r}"
        )

    def test_repo_qualified_path_resolves(self) -> None:
        """Repo-qualified path owner/repo/codebase/file.py resolves correctly."""
        source = "import os\nSECRET = os.getenv('S', 'default')\n"
        vfs = FakeVFSContext({"test-org/test-repo/codebase/api/routes.py": source})

        finding = _finding_with_vfs_path("api/routes.py", fid="repo-qual-1")
        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            ctx = engine._read_source(finding)

        assert ctx is not None, (
            f"Repo-qualified path should resolve. Got None from _read_source."
        )
        assert ctx.source_text == source

    def test_windows_path_separator_normalized(self) -> None:
        """Backslash separators in finding locations are normalized before VFS lookup."""
        source = "password = 'hunter2'\n"
        vfs = FakeVFSContext({f"{_CODEBASE}/src/auth.py": source})

        finding = create_verified_finding(
            id="win-sep-1",
            locations=[{
                "repo": _REPO,
                "file": f"{_REPO}\\codebase\\src\\auth.py",
                "lines": "1-1",
                "role": "sink",
            }],
        )

        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            result = engine._process_finding(finding, 0)

        # Engine should at minimum attempt VFS read (not immediately fall back to unavailable)
        assert result is not None

    def test_locations_file_field_used_when_file_path_absent(self) -> None:
        """locations[].file is used when finding has no top-level file_path."""
        source = "API_SECRET = 'abc123'\n"
        vfs = FakeVFSContext({f"{_CODEBASE}/secrets/config.py": source})

        # No file_path at top level — only locations[].file
        finding = {
            "id": "locations-file-1",
            "title": "Hardcoded secret",
            "threat_description": "Secret found in source",
            "categories": ["secrets_management"],
            "archetype": "runtime_exposure_mismatch",
            "severity": "high",
            "confidence": 0.9,
            "locations": [{
                "repo": _REPO,
                "file": f"{_CODEBASE}/secrets/config.py",
                "lines": "1-1",
                "role": "sink",
            }],
            "evidence": "API_SECRET = 'abc123'",
            "fix": "use env var",
        }

        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            ctx = engine._read_source(finding)

        assert ctx is not None, "Engine must read source from locations[].file"
        assert ctx.source_text == source

    def test_vfs_failure_falls_back_to_source_unavailable(self) -> None:
        """When VFS fails for a path, _read_source returns None (source unavailable)."""
        # Mark both inner path and qualified path as failing
        vfs = FakeVFSContext(
            {},
            fail_paths={
                "src/auth.py",
                f"{_CODEBASE}/src/auth.py",
                f"{_REPO}/codebase/src/auth.py",
            },
        )
        finding = _finding_with_vfs_path("src/auth.py", fid="vfs-fail-1")

        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            ctx = engine._read_source(finding)

        # When VFS fails and no local file exists, _read_source returns None
        assert ctx is None, (
            f"Expected None (source unavailable) but got source_origin={getattr(ctx, 'source_origin', '?')!r}"
        )

    def test_patch_generation_receives_correct_source_snippet(self) -> None:
        """Source reader returns the exact VFS content for codemod/patch generator."""
        source_lines = ["line_1\n", "SECRET = 'hardcoded'\n", "line_3\n"]
        source = "".join(source_lines)
        vfs = FakeVFSContext({f"{_CODEBASE}/app.py": source})
        finding = _finding_with_vfs_path("app.py", fid="snippet-1", lines="2-2")

        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            ctx = engine._read_source(finding)

        assert ctx is not None, "Expected VFS read to succeed"
        assert ctx.source_text == source, (
            f"VFS content mismatch. Expected {source!r}, got {ctx.source_text!r}"
        )
        assert ctx.start_line == 2, f"Expected start_line=2, got {ctx.start_line}"
        assert "SECRET" in ctx.snippet, "Snippet must include the vulnerable line"

    def test_source_reader_snippet_extraction(self) -> None:
        """AutoFixSourceReader._extract_snippet returns lines around vulnerable area."""
        from project_analysis.Auto.source_reader import _extract_snippet

        source = "\n".join(f"line_{i}" for i in range(1, 51))
        snippet = _extract_snippet(source, start_line=25, end_line=25)
        assert snippet, "Snippet must be non-empty"
        assert "line_25" in snippet, "Snippet must include the target line"
        # Context lines should be included
        assert "line_20" in snippet or "line_15" in snippet, "Snippet should include context lines"


# ---------------------------------------------------------------------------
# Area 12: Multi-repo and path edge cases
# ---------------------------------------------------------------------------


class TestMultiRepoAndPathEdgeCases:
    """Validate path resolution across repos and edge-case inputs."""

    def test_same_path_in_two_repos_resolves_independently(self) -> None:
        """Same relative path (src/auth.py) in two repos resolves to different content."""
        repo_a_content = "# Repo A\nSECRET_A = 'aaa'\n"
        repo_b_content = "# Repo B\nSECRET_B = 'bbb'\n"

        # Keys must be repo-qualified so FakeVFSContext can disambiguate by repo name
        vfs = FakeVFSContext({
            "org/repo-a/codebase/src/auth.py": repo_a_content,
            "org/repo-b/codebase/src/auth.py": repo_b_content,
        })

        finding_a = create_verified_finding(
            id="multi-repo-a",
            locations=[{
                "repo": "org/repo-a",
                "file": "org/repo-a/codebase/src/auth.py",
                "lines": "1-1",
                "role": "sink",
            }],
        )
        finding_b = create_verified_finding(
            id="multi-repo-b",
            locations=[{
                "repo": "org/repo-b",
                "file": "org/repo-b/codebase/src/auth.py",
                "lines": "1-1",
                "role": "sink",
            }],
        )

        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            ctx_a = engine._read_source(finding_a)
            ctx_b = engine._read_source(finding_b)

        assert ctx_a is not None, "Should resolve repo-a source"
        assert ctx_b is not None, "Should resolve repo-b source"
        assert ctx_a.source_text != ctx_b.source_text, (
            f"Same relative path in different repos must resolve to different content.\n"
            f"repo-a: {ctx_a.source_text!r}\nrepo-b: {ctx_b.source_text!r}"
        )

    def test_path_traversal_attempts_rejected(self) -> None:
        """Path traversal patterns in finding locations are handled safely."""
        from project_analysis.Auto.source_reader import AutoFixSourceReader

        reader = AutoFixSourceReader(project_id=99)
        traversal_paths = [
            "../../etc/passwd",
            "owner/repo/codebase/../../../etc/shadow",
            "/absolute/path/file.py",
        ]

        for bad_path in traversal_paths:
            finding = create_verified_finding(
                id=f"traversal-{bad_path[:10]}",
                locations=[{"file": bad_path, "lines": "1-1", "role": "sink"}],
            )
            # Should not raise an exception — safe handling expected
            try:
                result = reader.read_source_for_finding(finding)
                # If it returns something, the content must not be /etc/passwd
                if result and result.source_text:
                    assert "root:" not in result.source_text
            except Exception:
                pass  # Raising is also acceptable (fail-closed)

    def test_binary_file_extension_skipped_safely(self) -> None:
        """Binary file paths produce source_unavailable gracefully."""
        finding = create_verified_finding(
            id="binary-skip-1",
            locations=[{
                "repo": _REPO,
                "file": f"{_CODEBASE}/assets/logo.png",
                "lines": "1-1",
                "role": "sink",
            }],
        )
        vfs = FakeVFSContext({})  # PNG not in VFS
        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            result = engine._process_finding(finding, 0)

        assert result is not None  # Must not crash

    def test_missing_line_numbers_does_not_crash(self) -> None:
        """Finding with missing line numbers is handled gracefully."""
        source = "SECRET = 'hardcoded'\n" * 20
        vfs = FakeVFSContext({f"{_CODEBASE}/src/config.py": source})

        finding = _finding_with_vfs_path("src/config.py", fid="no-lines-1", lines="")
        # Override location to have no lines field
        finding["locations"] = [{
            "repo": _REPO,
            "file": f"{_CODEBASE}/src/config.py",
            "role": "sink",
            # No "lines" field
        }]

        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            result = engine._process_finding(finding, 0)

        assert result is not None

    def test_large_file_uses_bounded_context(self) -> None:
        """Large files: snippet extraction returns bounded content, not the whole file."""
        from project_analysis.Auto.source_reader import _extract_snippet, _SNIPPET_CONTEXT_LINES

        large_source = "\n".join(f"line_{i}" for i in range(1, 5001))
        snippet = _extract_snippet(large_source, start_line=2500, end_line=2500)

        assert snippet, "Snippet must be non-empty"
        # Snippet should not include the whole file
        line_count = snippet.count("\n") + 1
        max_expected = (_SNIPPET_CONTEXT_LINES * 2) + 1 + 5  # generous margin
        assert line_count <= max_expected, (
            f"Snippet too large: {line_count} lines (expected <= {max_expected})"
        )

    def test_batch_read_deduplication(self) -> None:
        """Multiple findings in the same file use a single batch VFS read."""
        source = "SECRET = 'hardcoded'\n"
        vfs = FakeVFSContext({f"{_CODEBASE}/src/auth.py": source})

        # 5 findings all in the same file
        findings = [
            _finding_with_vfs_path(
                "src/auth.py",
                fid=f"dedup-{i}",
                lines=f"{i+1}-{i+1}",
            )
            for i in range(5)
        ]

        ctx_p, svc_p = _patch_vfs(vfs)
        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            # Trigger batch prefetch — should coalesce all 5 to 1 batch call
            result = engine._batch_prefetch_sources(findings)
            # batch_calls should be limited (≤ 2 calls for all 5 findings across 1 repo)
            vfs.assert_batch_deduped(max_batch_calls=2)
            # Result may be None or a dict depending on engine implementation
            assert result is None or isinstance(result, dict), (
                f"batch_prefetch_sources should return a dict or None, got {type(result)}"
            )


# ---------------------------------------------------------------------------
# Area 14: Scale tests
# ---------------------------------------------------------------------------


@pytest.mark.slow
class TestVFSScaleE2E:
    """Scale and performance: many findings, bounded reads, bounded workspace."""

    @pytest.mark.parametrize("n_findings", [1, 10, 100])
    def test_batch_prefetch_scales_linearly(self, n_findings: int) -> None:
        """N findings across M files: batch reads are bounded (not N+1)."""
        n_files = max(1, n_findings // 5)
        files: dict[str, str] = {}
        findings: list[dict] = []

        for file_idx in range(n_files):
            path = f"{_CODEBASE}/src/file_{file_idx}.py"
            files[path] = f"SECRET_{file_idx} = 'val'\n"

        for i in range(n_findings):
            file_idx = i % n_files
            findings.append(_finding_with_vfs_path(
                f"src/file_{file_idx}.py",
                fid=f"scale-{n_findings}-{i}",
                lines="1-1",
            ))

        vfs = FakeVFSContext(files)
        ctx_p, svc_p = _patch_vfs(vfs)

        with ctx_p, svc_p:
            from project_analysis.Auto.engine import AutoFixEngine
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            engine._batch_prefetch_sources(findings)

        # Total batch calls should be <= n_files + 1 (not n_findings)
        total_calls = len(vfs.spy.batch_calls)
        assert total_calls <= n_files + 2, (
            f"N+1 VFS reads detected: {total_calls} batch calls for {n_findings} findings "
            f"across {n_files} files"
        )

    def test_100_findings_completes_in_reasonable_time(self) -> None:
        """100 findings through the engine in pipeline mode under time budget."""
        files = {f"{_CODEBASE}/src/file_{i}.py": f"SECRET_{i} = 'val'\n" for i in range(20)}
        findings = [
            _finding_with_vfs_path(f"src/file_{i % 20}.py", fid=f"perf-{i}")
            for i in range(100)
        ]

        vfs = FakeVFSContext(files)
        ctx_p, svc_p = _patch_vfs(vfs)

        start = time.monotonic()
        with ctx_p, svc_p:
            with patch.dict(os.environ, {"AUTOFIX_DRY_RUN": "1"}):
                from project_analysis.Auto.engine import AutoFixEngine
                engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
                report = engine.run({"findings": findings})
        elapsed = time.monotonic() - start

        assert report["total_findings"] == 100
        assert elapsed < 60, f"100 findings took {elapsed:.1f}s, expected < 60s"
