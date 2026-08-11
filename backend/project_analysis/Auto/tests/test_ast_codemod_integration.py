"""Integration tests: D2 AST JS/TS codemods plugged into D1 patch stage.

Verifies:
  - AST path is selected for supported JS/TS hardcoded-secret findings
  - AST path is selected for supported missing-auth findings
  - Unsupported JS/TS patterns fall back to legacy codemod
  - AST failure falls back safely
  - AST no-op does not create an unsafe patch
  - Metadata records patch_source / ast_attempted / ast_safety_passed / fallback_used
  - Non-JS/TS (Python) codemods are not affected
  - Existing PatchResult shape is preserved
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from project_analysis.Auto.codemods.ast_js_ts import (
    ast_hardcoded_secret_js_ts_fix,
    ast_missing_auth_js_ts_fix,
)
from project_analysis.Auto.codemods.ast_js_ts.parser import parse_js_ts
from project_analysis.Auto.codemods.base import PatchResult
from project_analysis.Auto.registry import get_pattern_for_finding

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_METADATA_KEYS = {"patch_source", "ast_attempted", "ast_safety_passed", "fallback_used"}

# Multi-line source fixtures so the single-line change stays well under the
# 50% rewrite guard in safety.validate_no_full_file_rewrite.
_JS_SECRET_SRC = """\
const express = require("express");
const app = express();

const jwtToken = "my-secret-value";

app.get("/healthz", (_req, res) => res.send("ok"));
app.listen(3000);
"""

_TS_SECRET_SRC = """\
import express from "express";
const app = express();

const jwtToken: string = "secret123";

app.get("/healthz", (_req, res) => res.send("ok"));
app.listen(3000);
"""

_JS_AUTH_SRC = """\
const express = require("express");
const router = express.Router();

router.get("/admin/audit", auditHandler);

module.exports = router;
"""


def _ts_available() -> bool:
    try:
        return parse_js_ts("const x = 1;", "javascript") is not None
    except Exception:
        return False


def _secret_finding(file_path: str, lines: str = "4-4") -> dict:
    return {
        "title": "Hardcoded JWT secret token in source",
        "archetype": "runtime_exposure_mismatch",
        "categories": ["hardcoded-credentials"],
        "severity": "high",
        "confidence": 0.9,
        "locations": [{"repo": "test", "file": file_path, "lines": lines, "role": "api"}],
        "evidence": "jwtToken",
        "attack": {},
        "exploit": "",
        "impact": "",
        "fix": "Move secret to env var",
    }


def _auth_finding(file_path: str, lines: str = "4-4") -> dict:
    return {
        "title": "Missing authorization middleware on route",
        "archetype": "authorization_invariant_violation",
        "categories": ["broken-access-control"],
        "severity": "high",
        "confidence": 0.9,
        "locations": [{"repo": "test", "file": file_path, "lines": lines, "role": "api"}],
        "evidence": "",
        "attack": {},
        "exploit": "",
        "impact": "",
        "fix": "Add auth middleware",
    }


def _python_finding(file_path: str) -> dict:
    return {
        "title": "Hardcoded JWT Secret Key",
        "archetype": "runtime_exposure_mismatch",
        "categories": ["misconfiguration"],
        "severity": "high",
        "confidence": 0.9,
        "locations": [{"repo": "test", "file": file_path, "lines": "1-1", "role": "api"}],
        "evidence": 'SECRET_KEY = "hardcoded"',
        "attack": {},
        "exploit": "",
        "impact": "",
        "fix": "Move to env var",
    }


def _assert_metadata_keys(result: PatchResult) -> None:
    """Every result must carry all four integration metadata fields."""
    for key in _METADATA_KEYS:
        assert key in result.metadata, f"missing metadata key: {key}"


def _assert_patch_result_shape(result: PatchResult) -> None:
    """PatchResult must have the standard fields regardless of path taken."""
    assert isinstance(result.original_code, str)
    assert isinstance(result.modified_code, str)
    assert isinstance(result.diff, str)
    assert isinstance(result.success, bool)
    assert isinstance(result.metadata, dict)


# ===================================================================
# 1. AST path selected for supported JS hardcoded-secret finding
# ===================================================================


class TestASTPathHardcodedSecret:
    def test_ast_selected_and_succeeds(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        f = tmp_path / "config.js"
        f.write_text(_JS_SECRET_SRC, encoding="utf-8")
        finding = _secret_finding(str(f))

        result = ast_hardcoded_secret_js_ts_fix(str(f), finding, {})

        _assert_patch_result_shape(result)
        _assert_metadata_keys(result)
        assert result.success is True
        assert result.metadata["patch_source"] == "ast_js_ts"
        assert result.metadata["ast_attempted"] is True
        assert result.metadata["ast_safety_passed"] is True
        assert result.metadata["fallback_used"] is False
        assert result.metadata["engine"] == "ast"
        assert "process.env" in result.modified_code
        assert "my-secret-value" not in result.modified_code

    def test_ast_selected_for_typescript(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        f = tmp_path / "config.ts"
        f.write_text(_TS_SECRET_SRC, encoding="utf-8")
        finding = _secret_finding(str(f))

        result = ast_hardcoded_secret_js_ts_fix(str(f), finding, {})

        _assert_metadata_keys(result)
        assert result.metadata["patch_source"] == "ast_js_ts"
        assert result.metadata["ast_attempted"] is True

    def test_registry_routes_js_secret_to_ast_codemod(self) -> None:
        finding = _secret_finding("app.js")
        pattern = get_pattern_for_finding(finding)
        assert pattern is not None
        assert pattern.id == "hardcoded_secret_js"
        assert pattern.codemod_function is ast_hardcoded_secret_js_ts_fix

    def test_registry_routes_ts_secret_to_ast_codemod(self) -> None:
        finding = _secret_finding("app.ts")
        pattern = get_pattern_for_finding(finding)
        assert pattern is not None
        assert pattern.id == "hardcoded_secret_ts"
        assert pattern.codemod_function is ast_hardcoded_secret_js_ts_fix


# ===================================================================
# 2. AST path selected for supported missing-auth finding
# ===================================================================


class TestASTPathMissingAuth:
    def test_ast_selected_and_succeeds(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        f = tmp_path / "routes.js"
        f.write_text(_JS_AUTH_SRC, encoding="utf-8")
        finding = _auth_finding(str(f))

        result = ast_missing_auth_js_ts_fix(str(f), finding, {})

        _assert_patch_result_shape(result)
        _assert_metadata_keys(result)
        assert result.metadata["ast_attempted"] is True
        if result.success:
            assert result.metadata["patch_source"] in ("ast_js_ts", "legacy")
            assert "authMiddleware" in result.modified_code
            if result.metadata["patch_source"] == "ast_js_ts":
                assert result.metadata["ast_safety_passed"] is True
                assert result.metadata["fallback_used"] is False
            else:
                assert result.metadata["fallback_used"] is True

    def test_registry_routes_js_auth_to_ast_codemod(self) -> None:
        finding = _auth_finding("routes.js")
        pattern = get_pattern_for_finding(finding)
        assert pattern is not None
        assert pattern.id == "missing_auth_check_js"
        assert pattern.codemod_function is ast_missing_auth_js_ts_fix


# ===================================================================
# 3. Unsupported JS/TS pattern falls back to legacy codemod
# ===================================================================


class TestLegacyFallback:
    def test_ast_no_match_falls_back_to_legacy(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        no_secret_src = (
            'const express = require("express");\n'
            "const app = express();\n"
            'console.log("hello");\n'
            'app.get("/healthz", (_req, res) => res.send("ok"));\n'
        )
        f = tmp_path / "app.js"
        f.write_text(no_secret_src, encoding="utf-8")
        finding = _secret_finding(str(f))

        result = ast_hardcoded_secret_js_ts_fix(str(f), finding, {})

        _assert_patch_result_shape(result)
        _assert_metadata_keys(result)
        assert result.metadata["ast_attempted"] is True
        assert result.metadata["fallback_used"] is True
        assert result.metadata["fallback_reason"] == "ast_no_match"
        assert result.metadata["engine"] == "regex_fallback"

    def test_tree_sitter_unavailable_falls_back(self, tmp_path: Path) -> None:
        f = tmp_path / "config.js"
        f.write_text(_JS_SECRET_SRC, encoding="utf-8")
        finding = _secret_finding(str(f))

        with patch(
            "project_analysis.Auto.codemods.ast_js_ts.parse_js_ts",
            return_value=None,
        ):
            result = ast_hardcoded_secret_js_ts_fix(str(f), finding, {})

        _assert_metadata_keys(result)
        assert result.metadata["ast_attempted"] is False
        assert result.metadata["fallback_used"] is True
        assert result.metadata["fallback_reason"] == "tree_sitter_unavailable"

    def test_unknown_extension_falls_back(self, tmp_path: Path) -> None:
        f = tmp_path / "config.xyz"
        f.write_text(_JS_SECRET_SRC, encoding="utf-8")
        finding = _secret_finding(str(f))

        result = ast_hardcoded_secret_js_ts_fix(str(f), finding, {})

        _assert_metadata_keys(result)
        assert result.metadata["ast_attempted"] is False
        assert result.metadata["fallback_used"] is True
        assert result.metadata["fallback_reason"] == "unknown_extension"


# ===================================================================
# 4. AST failure falls back safely
# ===================================================================


class TestASTFailureFallback:
    def test_ast_exception_falls_back(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        f = tmp_path / "config.js"
        f.write_text(_JS_SECRET_SRC, encoding="utf-8")
        finding = _secret_finding(str(f))

        with patch(
            "project_analysis.Auto.codemods.ast_js_ts.apply_ast_hardcoded_secret",
            side_effect=RuntimeError("simulated AST failure"),
        ):
            result = ast_hardcoded_secret_js_ts_fix(str(f), finding, {})

        _assert_patch_result_shape(result)
        _assert_metadata_keys(result)
        assert result.metadata["ast_attempted"] is True
        assert result.metadata["ast_safety_passed"] is False
        assert result.metadata["fallback_used"] is True
        assert "ast_exception" in result.metadata["fallback_reason"]

    def test_unreadable_file_returns_noop(self) -> None:
        result = ast_hardcoded_secret_js_ts_fix(
            "/nonexistent/path/file.js",
            _secret_finding("/nonexistent/path/file.js"),
            {},
        )

        _assert_patch_result_shape(result)
        _assert_metadata_keys(result)
        assert result.success is False
        assert result.metadata["patch_source"] == "no_patch"
        assert result.metadata["ast_attempted"] is False
        assert result.metadata["fallback_used"] is False


# ===================================================================
# 5. AST no-op does not create unsafe patch
# ===================================================================


class TestASTNoopSafety:
    def test_noop_on_already_env_value(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        safe_src = (
            'const express = require("express");\n'
            "const app = express();\n"
            'const API_KEY = process.env.API_KEY ?? "";\n'
            "app.listen(3000);\n"
        )
        f = tmp_path / "config.js"
        f.write_text(safe_src, encoding="utf-8")
        finding = _secret_finding(str(f), lines="3-3")

        result = ast_hardcoded_secret_js_ts_fix(str(f), finding, {})

        _assert_metadata_keys(result)
        if result.success:
            assert result.modified_code != result.original_code
        else:
            assert result.diff == "" or result.original_code == result.modified_code

    def test_noop_on_import_statement(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        import_src = 'import token from "jsonwebtoken";\nconst app = {};\napp.run();\n'
        f = tmp_path / "app.js"
        f.write_text(import_src, encoding="utf-8")
        finding = _secret_finding(str(f), lines="1-1")

        result = ast_hardcoded_secret_js_ts_fix(str(f), finding, {})

        _assert_metadata_keys(result)
        if result.success:
            assert "import token" in result.modified_code

    def test_safety_failure_triggers_fallback(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        f = tmp_path / "config.js"
        f.write_text(_JS_SECRET_SRC, encoding="utf-8")
        finding = _secret_finding(str(f))

        from project_analysis.Auto.codemods.ast_js_ts.safety import SafetyResult

        with patch(
            "project_analysis.Auto.codemods.ast_js_ts.validate_patch",
            return_value=SafetyResult.fail("simulated safety failure"),
        ):
            result = ast_hardcoded_secret_js_ts_fix(str(f), finding, {})

        _assert_metadata_keys(result)
        assert result.metadata["ast_attempted"] is True
        assert result.metadata["ast_safety_passed"] is False
        assert result.metadata["fallback_used"] is True
        assert "safety_failed" in result.metadata["fallback_reason"]


# ===================================================================
# 6. Metadata records patch_source correctly for each path
# ===================================================================


class TestMetadataPatchSource:
    def test_ast_success_records_ast_js_ts(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        f = tmp_path / "config.js"
        f.write_text(_JS_SECRET_SRC, encoding="utf-8")

        result = ast_hardcoded_secret_js_ts_fix(str(f), _secret_finding(str(f)), {})

        assert result.metadata["patch_source"] == "ast_js_ts"

    def test_legacy_fallback_records_legacy(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        f = tmp_path / "config.js"
        f.write_text(_JS_SECRET_SRC, encoding="utf-8")
        finding = _secret_finding(str(f))

        with patch(
            "project_analysis.Auto.codemods.ast_js_ts.apply_ast_hardcoded_secret",
            return_value=(_JS_SECRET_SRC, False),
        ):
            result = ast_hardcoded_secret_js_ts_fix(str(f), finding, {})

        if result.success:
            assert result.metadata["patch_source"] == "legacy"
        else:
            assert result.metadata["patch_source"] == "no_patch"

    def test_all_fail_records_no_patch(self, tmp_path: Path) -> None:
        no_secret_src = 'const express = require("express");\nconst app = express();\nconsole.log("hello");\n'
        f = tmp_path / "app.js"
        f.write_text(no_secret_src, encoding="utf-8")

        with patch(
            "project_analysis.Auto.codemods.ast_js_ts.parse_js_ts",
            return_value=None,
        ):
            result = ast_hardcoded_secret_js_ts_fix(str(f), _secret_finding(str(f)), {})

        if not result.success:
            assert result.metadata["patch_source"] in ("no_patch", "legacy")


# ===================================================================
# 7. Non-JS/TS codemods are not affected
# ===================================================================


class TestNonJSTSCodemods:
    def test_python_finding_routes_to_python_codemod(self) -> None:
        finding = _python_finding("backend/auth.py")
        pattern = get_pattern_for_finding(finding)
        assert pattern is not None
        assert pattern.id == "hardcoded_secret"
        assert pattern.language == "python"
        assert pattern.codemod_function is not ast_hardcoded_secret_js_ts_fix

    def test_python_codemod_has_no_ast_metadata(self, tmp_path: Path) -> None:
        src = 'SECRET_KEY = "hardcoded"\n'
        f = tmp_path / "auth.py"
        f.write_text(src, encoding="utf-8")

        from project_analysis.Auto.codemods import apply_hardcoded_secret_fix

        result = apply_hardcoded_secret_fix(str(f), _python_finding(str(f)), {})

        assert "ast_attempted" not in result.metadata
        assert "patch_source" not in result.metadata

    def test_java_finding_does_not_route_to_ast(self) -> None:
        finding = {
            "title": "Hardcoded secret in Java source",
            "archetype": "runtime_exposure_mismatch",
            "categories": ["hardcoded-credentials"],
            "severity": "high",
            "confidence": 0.9,
            "locations": [{"repo": "test", "file": "App.java", "lines": "1-1", "role": "api"}],
            "evidence": "",
            "attack": {},
            "exploit": "",
            "impact": "",
            "fix": "",
        }
        pattern = get_pattern_for_finding(finding)
        assert pattern is not None
        assert pattern.codemod_function is not ast_hardcoded_secret_js_ts_fix
        assert pattern.codemod_function is not ast_missing_auth_js_ts_fix


# ===================================================================
# 8. PatchResult shape is preserved
# ===================================================================


class TestPatchResultShape:
    def test_ast_success_returns_frozen_dataclass(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        f = tmp_path / "config.js"
        f.write_text(_JS_SECRET_SRC, encoding="utf-8")

        result = ast_hardcoded_secret_js_ts_fix(str(f), _secret_finding(str(f)), {})

        assert isinstance(result, PatchResult)
        assert isinstance(result.original_code, str)
        assert isinstance(result.modified_code, str)
        assert isinstance(result.diff, str)
        assert isinstance(result.success, bool)
        assert isinstance(result.metadata, dict)

    def test_fallback_returns_frozen_dataclass(self, tmp_path: Path) -> None:
        f = tmp_path / "app.js"
        f.write_text(_JS_SECRET_SRC, encoding="utf-8")

        with patch(
            "project_analysis.Auto.codemods.ast_js_ts.parse_js_ts",
            return_value=None,
        ):
            result = ast_hardcoded_secret_js_ts_fix(str(f), _secret_finding(str(f)), {})

        assert isinstance(result, PatchResult)
        assert hasattr(result, "original_code")
        assert hasattr(result, "modified_code")
        assert hasattr(result, "diff")
        assert hasattr(result, "success")
        assert hasattr(result, "metadata")

    def test_noop_returns_frozen_dataclass(self) -> None:
        result = ast_hardcoded_secret_js_ts_fix(
            "/nonexistent/file.js",
            _secret_finding("/nonexistent/file.js"),
            {},
        )
        assert isinstance(result, PatchResult)
        assert result.success is False


# ===================================================================
# 9. Missing-auth wrapper metadata (mirrors hardcoded-secret tests)
# ===================================================================


class TestMissingAuthMetadata:
    def test_auth_ast_exception_has_correct_metadata(self, tmp_path: Path) -> None:
        if not _ts_available():
            pytest.skip("tree-sitter not available")

        f = tmp_path / "routes.js"
        f.write_text(_JS_AUTH_SRC, encoding="utf-8")
        finding = _auth_finding(str(f))

        with patch(
            "project_analysis.Auto.codemods.ast_js_ts.apply_ast_missing_auth_guard",
            side_effect=RuntimeError("simulated"),
        ):
            result = ast_missing_auth_js_ts_fix(str(f), finding, {})

        _assert_metadata_keys(result)
        assert result.metadata["ast_attempted"] is True
        assert result.metadata["fallback_used"] is True

    def test_auth_unreadable_file(self) -> None:
        result = ast_missing_auth_js_ts_fix(
            "/nonexistent/routes.js",
            _auth_finding("/nonexistent/routes.js"),
            {},
        )

        _assert_metadata_keys(result)
        assert result.metadata["patch_source"] == "no_patch"
        assert result.metadata["fallback_used"] is False
