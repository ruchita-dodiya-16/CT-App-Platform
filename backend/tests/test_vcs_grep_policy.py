"""Tests for bounded VFS grep policy."""

from __future__ import annotations

import time

import pytest

from services import vcs_grep_policy as policy


class TestResolveGrepCandidatePaths:
    def test_without_file_glob_limits_to_config_like_paths(self):
        blobs = [
            "src/app/main.py",
            "Dockerfile",
            "docker-compose.yml",
            "README.md",
            "node_modules/pkg/index.js",
        ]
        paths, applied, total, truncated = policy.resolve_grep_candidate_paths(blobs, file_glob=None)
        assert "Dockerfile" in paths
        assert "docker-compose.yml" in paths
        assert "src/app/main.py" not in paths
        assert "README.md" not in paths
        assert applied == policy.DEFAULT_RUNTIME_GREP_GLOBS
        assert total == 2

    def test_with_file_glob_uses_only_that_pattern(self):
        blobs = ["src/a.py", "src/b.js", "Dockerfile"]
        paths, applied, total, truncated = policy.resolve_grep_candidate_paths(blobs, file_glob="*.py")
        assert paths == ["src/a.py"]
        assert applied == ("*.py",)
        assert total == 1
        assert not truncated

    def test_caps_candidate_files(self, monkeypatch):
        monkeypatch.setattr(policy, "MAX_GREP_FILES", 2)
        blobs = [f"docker-compose-{i}.yml" for i in range(5)]
        paths, _, total, truncated = policy.resolve_grep_candidate_paths(blobs, file_glob="docker-compose-*.yml")
        assert len(paths) == 2
        assert total == 5
        assert truncated

    def test_dockerfile_scanned_before_generic_yaml(self):
        blobs = ["z.yaml", "Dockerfile", "a.yml"]
        paths, _, _, _ = policy.resolve_grep_candidate_paths(blobs, file_glob=None)
        assert paths[0] == "Dockerfile"


class TestEffectiveGrepDeadline:
    def test_reserves_seconds_before_stage_deadline(self):
        deadline = time.monotonic() + 100.0
        effective = policy.effective_grep_deadline(deadline)
        assert effective is not None
        assert effective < deadline
        assert effective <= deadline - policy.GREP_DEADLINE_RESERVE_SECONDS


class TestFormatGrepToolOutput:
    def test_includes_footer_when_truncated(self):
        result = policy.GrepFilesResult(
            matches=[{"path": "Dockerfile", "line": 1, "content": "FROM python"}],
            scanned_files=1,
            candidate_files=10,
            truncated_files=True,
            truncated_matches=False,
            applied_file_globs=("**/Dockerfile",),
            deadline_exceeded=False,
        )
        out = policy.format_grep_tool_output(result)
        assert "FROM python" in out
        assert "vfs_grep:" in out
        assert "truncated_files" in out
