"""Tests for shared.file_utils."""

from pathlib import Path

import pytest

from shared.file_utils import ensure_dir, file_exists, human_size, safe_join, temp_dir


class TestSafeJoin:
    def test_normal(self, tmp_path):
        result = safe_join(tmp_path, "sub", "file.txt")
        assert str(result).startswith(str(tmp_path))

    def test_traversal(self, tmp_path):
        with pytest.raises(ValueError, match="Path traversal"):
            safe_join(tmp_path, "..", "..", "etc", "passwd")


class TestEnsureDir:
    def test_creates_dir(self, tmp_path):
        target = tmp_path / "a" / "b" / "c"
        result = ensure_dir(target)
        assert result.is_dir()


class TestTempDir:
    def test_creates(self):
        d = temp_dir()
        assert d.is_dir()


class TestHumanSize:
    def test_bytes(self):
        assert human_size(500) == "500 B"

    def test_kb(self):
        assert "KB" in human_size(2048)

    def test_mb(self):
        assert "MB" in human_size(5 * 1024 * 1024)

    def test_negative(self):
        assert human_size(-1) == "0 B"


class TestFileExists:
    def test_exists(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_text("x")
        assert file_exists(f)

    def test_not_exists(self):
        assert not file_exists("/nonexistent/path/file.txt")
