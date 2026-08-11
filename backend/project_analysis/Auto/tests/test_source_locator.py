"""Tests for the Source Locator module.

Verifies:
- high confidence (>= 0.75) → "resolved"
- medium confidence (0.50–0.74) → "medium_confidence"
- low confidence (< 0.50) → "unresolved"
- standard reader success → resolved, confidence 1.0
- Finding with no terms → unresolved
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from project_analysis.Auto.source_locator import (
    SourceResolution,
    _extract_search_terms,
    locate_source,
)


# ---------------------------------------------------------------------------
# Search term extraction
# ---------------------------------------------------------------------------


class TestExtractSearchTerms:
    def test_extracts_function_name(self):
        finding = {"function": "authenticateUser", "description": ""}
        terms = _extract_search_terms(finding)
        assert "authenticateUser" in terms

    def test_extracts_route_from_execution_path(self):
        finding = {"execution_path": "req → validateToken → authMiddleware"}
        terms = _extract_search_terms(finding)
        # Should extract the symbol segments.
        combined = " ".join(terms)
        assert "authMiddleware" in combined or "validateToken" in combined

    def test_skips_common_words(self):
        finding = {"description": "function returns error when null value this none"}
        terms = _extract_search_terms(finding)
        for word in ("function", "returns", "error", "when", "null", "value", "this", "none"):
            assert word not in terms

    def test_empty_finding_returns_empty(self):
        assert _extract_search_terms({}) == []

    def test_caps_at_20_terms(self):
        finding = {
            "description": "alpha beta gamma delta epsilon zeta eta theta iota kappa "
                           "lambda mu nuterm xi omicron pifunc rho sigma tau upsilon phi"
        }
        terms = _extract_search_terms(finding)
        assert len(terms) <= 20


# ---------------------------------------------------------------------------
# locate_source — standard reader succeeds
# ---------------------------------------------------------------------------


class TestLocateSourceStandardReader:
    def test_standard_reader_success_returns_resolved(self):
        mock_ctx = MagicMock()
        mock_ctx.path_inside_repo = "src/auth.py"
        mock_reader = MagicMock()
        mock_reader.read.return_value = mock_ctx

        finding = {"function": "login", "file_path": "src/auth.py"}
        result = locate_source(finding, project_id=1, source_reader=mock_reader, repo_full_name="owner/repo")

        assert result.status == "resolved"
        assert result.confidence == 1.0
        assert result.primary_path == "src/auth.py"
        assert result.primary_source is mock_ctx

    def test_standard_reader_raises_falls_through(self):
        mock_reader = MagicMock()
        mock_reader.read.side_effect = Exception("not found")

        finding = {"function": "login"}
        # With no VFS terms and no reader success, should return unresolved.
        with patch("project_analysis.Auto.source_locator._vfs_search", return_value=[]):
            result = locate_source(finding, project_id=1, source_reader=mock_reader, repo_full_name="owner/repo")
        assert result.status == "unresolved"


# ---------------------------------------------------------------------------
# locate_source — VFS search results
# ---------------------------------------------------------------------------


class FakeSourceReader:
    """Reader that always returns None (path not directly resolvable)."""

    def read(self, finding):
        raise Exception("no direct path")


class TestLocateSourceVfsSearch:
    def _make_reader(self):
        return FakeSourceReader()

    @patch("project_analysis.Auto.source_locator._vfs_search")
    def test_high_confidence_candidate_resolved(self, mock_search):
        mock_search.return_value = [
            {"path": "src/auth/login.py", "confidence": 0.85, "match_reason": "grep_match:authenticateUser"},
        ]
        finding = {"function": "authenticateUser", "repo": "owner/repo"}

        result = locate_source(finding, project_id=1, source_reader=self._make_reader(), repo_full_name="owner/repo")

        assert result.status == "resolved"
        assert result.confidence >= 0.75
        assert result.primary_path == "src/auth/login.py"

    @patch("project_analysis.Auto.source_locator._vfs_search")
    def test_medium_confidence_candidate(self, mock_search):
        mock_search.return_value = [
            {"path": "src/auth.py", "confidence": 0.62, "match_reason": "glob_match:*auth*"},
        ]
        finding = {"function": "authenticate", "repo": "owner/repo"}

        result = locate_source(finding, project_id=1, source_reader=self._make_reader(), repo_full_name="owner/repo")

        assert result.status == "medium_confidence"
        assert 0.50 <= result.confidence < 0.75

    @patch("project_analysis.Auto.source_locator._vfs_search")
    def test_low_confidence_returns_unresolved(self, mock_search):
        mock_search.return_value = [
            {"path": "README.md", "confidence": 0.30, "match_reason": "glob_match:*auth*"},
        ]
        finding = {"function": "authenticate"}

        result = locate_source(finding, project_id=1, source_reader=self._make_reader(), repo_full_name="owner/repo")

        assert result.status == "unresolved"
        assert result.confidence < 0.50

    @patch("project_analysis.Auto.source_locator._vfs_search")
    def test_no_candidates_returns_unresolved(self, mock_search):
        mock_search.return_value = []
        finding = {"function": "checkPermissions", "repo": "owner/repo"}

        result = locate_source(finding, project_id=1, source_reader=self._make_reader(), repo_full_name="owner/repo")

        assert result.status == "unresolved"

    @patch("project_analysis.Auto.source_locator._vfs_search")
    def test_to_metadata_includes_required_keys(self, mock_search):
        mock_search.return_value = [
            {"path": "src/vuln.py", "confidence": 0.80, "match_reason": "grep_match:exec_user_cmd"},
        ]
        finding = {"function": "exec_user_cmd", "repo": "owner/repo"}
        result = locate_source(finding, project_id=1, source_reader=self._make_reader(), repo_full_name="owner/repo")

        meta = result.to_metadata()
        assert "source_resolution_status" in meta
        assert "source_resolution_confidence" in meta
        assert "source_resolution_candidates" in meta

    @patch("project_analysis.Auto.source_locator._vfs_search")
    def test_multiple_candidates_sorted_by_confidence(self, mock_search):
        mock_search.return_value = [
            {"path": "src/a.py", "confidence": 0.55, "match_reason": "glob"},
            {"path": "src/b.py", "confidence": 0.82, "match_reason": "grep"},
            {"path": "src/c.py", "confidence": 0.70, "match_reason": "glob"},
        ]
        finding = {"function": "doSomething", "repo": "owner/repo"}
        result = locate_source(finding, project_id=1, source_reader=self._make_reader(), repo_full_name="owner/repo")

        # Best candidate should be src/b.py (0.82).
        assert result.primary_path == "src/b.py"
        assert result.status == "resolved"
