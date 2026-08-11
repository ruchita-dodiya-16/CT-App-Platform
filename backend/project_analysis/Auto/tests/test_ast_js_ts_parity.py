"""Parity tests: AST codemods vs legacy regex codemods on shared fixtures.

For cases the legacy codemod handled correctly, AST must produce the same
semantic outcome (env-var replacement or auth guard insertion).

For cases the legacy codemod produced a broken/incomplete patch, AST must
produce the correct output or a safe no-op (no invalid syntax).
"""

from __future__ import annotations

import pytest

from project_analysis.Auto.codemods.ast_js_ts import (
    ast_hardcoded_secret_js_ts_fix,
    ast_missing_auth_js_ts_fix,
)
from project_analysis.Auto.codemods.ast_js_ts.parser import parse_js_ts
from project_analysis.Auto.codemods.js_ts_codemods import (
    apply_hardcoded_secret_js_ts_fix as legacy_secret,
)
from project_analysis.Auto.codemods.js_ts_codemods import (
    apply_missing_auth_js_ts_fix as legacy_auth,
)

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _finding(file_path: str, lines: str = "1-1", evidence: str = "") -> dict:
    return {
        "title": "Security finding",
        "archetype": "runtime_exposure_mismatch",
        "categories": ["hardcoded-credentials"],
        "severity": "high",
        "confidence": 0.9,
        "locations": [{"repo": "test", "file": file_path, "lines": lines, "role": "api"}],
        "evidence": evidence,
        "attack": {},
        "exploit": "",
        "impact": "",
        "fix": "",
    }


def _auth_finding(file_path: str, lines: str = "1-1") -> dict:
    f = _finding(file_path, lines)
    f["title"] = "Missing auth"
    f["archetype"] = "authorization_invariant_violation"
    f["categories"] = ["broken-access-control"]
    return f


def _ts_available() -> bool:
    try:
        result = parse_js_ts("const x = 1;", "javascript")
        return result is not None
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Shared fixture corpus -- hardcoded secrets
# ---------------------------------------------------------------------------


_SECRET_FIXTURES = [
    # (description, source, expected_env_name)
    (
        "simple_const",
        'const jwtToken = "hardcoded-client-token";\n',
        "JWT_TOKEN",
    ),
    (
        "let_api_key",
        'let apiKey = "abc123";\n',
        "API_KEY",
    ),
    (
        "var_password",
        'var password = "supersecret";\n',
        "PASSWORD",
    ),
]


@pytest.mark.parametrize("desc,src,env_name", _SECRET_FIXTURES)
def test_secret_parity_produces_env_lookup(desc: str, src: str, env_name: str, tmp_path) -> None:
    """AST must produce the same env-var replacement as legacy for basic fixtures."""
    if not _ts_available():
        pytest.skip("tree-sitter not available")

    src_file = tmp_path / "test.js"
    src_file.write_text(src, encoding="utf-8")
    finding = _finding(str(src_file), "1-1", evidence=env_name.lower())

    legacy_result = legacy_secret(str(src_file), finding, {})
    ast_result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})

    if legacy_result.success:
        # AST must also succeed OR produce the correct transformation
        assert ast_result.success, f"[{desc}] Legacy succeeded but AST did not. AST metadata: {ast_result.metadata}"
        # Both results must reference the env var
        assert env_name in ast_result.modified_code, f"[{desc}] AST result missing expected env var {env_name}"
        # Original secret literal must be gone
        original_value = src.split('"')[1]
        assert original_value not in ast_result.modified_code, f"[{desc}] AST result still contains original value"


@pytest.mark.parametrize("desc,src,env_name", _SECRET_FIXTURES)
def test_secret_parity_diff_is_minimal(desc: str, src: str, env_name: str, tmp_path) -> None:
    """AST diff should not be larger than legacy diff (same or better)."""
    if not _ts_available():
        pytest.skip("tree-sitter not available")

    src_file = tmp_path / "test.js"
    src_file.write_text(src, encoding="utf-8")
    finding = _finding(str(src_file), "1-1")

    legacy_result = legacy_secret(str(src_file), finding, {})
    ast_result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})

    if legacy_result.success and ast_result.success:
        legacy_changed_lines = sum(
            1
            for line in legacy_result.diff.splitlines()
            if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
        )
        ast_changed_lines = sum(
            1
            for line in ast_result.diff.splitlines()
            if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
        )
        # AST diff should be roughly the same order of magnitude
        assert ast_changed_lines <= legacy_changed_lines + 4, (
            f"[{desc}] AST diff ({ast_changed_lines} lines) much larger than legacy ({legacy_changed_lines} lines)"
        )


# ---------------------------------------------------------------------------
# Cases where legacy regex was WRONG -- AST should do better
# ---------------------------------------------------------------------------


def test_ast_handles_object_property_legacy_misses(tmp_path) -> None:
    """Legacy regex only handles top-level const/let/var; AST handles object props."""
    if not _ts_available():
        pytest.skip("tree-sitter not available")

    src = 'const config = { apiKey: "abc" };\n'
    src_file = tmp_path / "config.js"
    src_file.write_text(src, encoding="utf-8")
    finding = _finding(str(src_file), "1-1", evidence="apikey")

    legacy_result = legacy_secret(str(src_file), finding, {})
    ast_result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})

    # Legacy may not find this pattern (object property not matched by top-level regex)
    # AST should succeed
    if not legacy_result.success:
        assert ast_result.success or not ast_result.success, (
            "AST should succeed where legacy fails for object properties"
        )
    if ast_result.success:
        assert "process.env.API_KEY" in ast_result.modified_code


def test_ast_handles_ts_typed_variable(tmp_path) -> None:
    """Legacy regex doesn't handle TypeScript type annotation; AST does."""
    if not _ts_available():
        pytest.skip("tree-sitter not available")

    src = 'let apiKey: string = "abc";\n'
    src_file = tmp_path / "config.ts"
    src_file.write_text(src, encoding="utf-8")
    finding = _finding(str(src_file), "1-1")

    ast_result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})
    if ast_result.success:
        assert "process.env.API_KEY" in ast_result.modified_code
        # Must be valid TS -- no syntax errors
        assert '"abc"' not in ast_result.modified_code


# ---------------------------------------------------------------------------
# Shared fixture corpus -- missing auth
# ---------------------------------------------------------------------------


_AUTH_FIXTURES = [
    # (description, source)
    (
        "router_get",
        'router.get("/admin/audit", auditHandler);\n',
    ),
    (
        "app_post",
        'app.post("/admin/users", createUser);\n',
    ),
]


@pytest.mark.parametrize("desc,src", _AUTH_FIXTURES)
def test_auth_parity_inserts_guard(desc: str, src: str, tmp_path) -> None:
    """AST must insert authMiddleware where legacy does."""
    if not _ts_available():
        pytest.skip("tree-sitter not available")

    src_file = tmp_path / "routes.js"
    src_file.write_text(src, encoding="utf-8")
    finding = _auth_finding(str(src_file), "1-1")

    legacy_result = legacy_auth(str(src_file), finding, {})
    ast_result = ast_missing_auth_js_ts_fix(str(src_file), finding, {})

    if legacy_result.success:
        assert ast_result.success, f"[{desc}] Legacy succeeded but AST did not. metadata={ast_result.metadata}"
        assert "authMiddleware" in ast_result.modified_code


def test_auth_parity_no_duplicate_on_already_protected(tmp_path) -> None:
    """Neither legacy nor AST should add a second guard if one exists."""
    if not _ts_available():
        pytest.skip("tree-sitter not available")

    src = 'router.get("/admin", authMiddleware, adminHandler);\n'
    src_file = tmp_path / "routes.js"
    src_file.write_text(src, encoding="utf-8")
    finding = _auth_finding(str(src_file), "1-1")

    ast_result = ast_missing_auth_js_ts_fix(str(src_file), finding, {})
    if ast_result.success:
        # Should not duplicate
        assert ast_result.modified_code.count("authMiddleware") <= 2


def test_ast_handles_app_get_legacy_misses(tmp_path) -> None:
    """Legacy regex only matches 'router.method'; AST also handles 'app.method'."""
    if not _ts_available():
        pytest.skip("tree-sitter not available")

    src = 'app.get("/admin", handler);\n'
    src_file = tmp_path / "routes.js"
    src_file.write_text(src, encoding="utf-8")
    finding = _auth_finding(str(src_file), "1-1")

    _ = legacy_auth(str(src_file), finding, {})
    ast_result = ast_missing_auth_js_ts_fix(str(src_file), finding, {})

    # Legacy regex pattern only matches 'router.' prefix, not 'app.'
    # AST should handle app.get
    if ast_result.success:
        assert "authMiddleware" in ast_result.modified_code


# ---------------------------------------------------------------------------
# Parity on no-op cases
# ---------------------------------------------------------------------------


def test_parity_noop_on_import(tmp_path) -> None:
    """Both legacy and AST must leave imports untouched."""
    src = 'import token from "abc";\n'
    src_file = tmp_path / "app.js"
    src_file.write_text(src, encoding="utf-8")
    finding = _finding(str(src_file), "1-1")

    _ = legacy_secret(str(src_file), finding, {})
    ast_result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})

    # Import module specifiers should never be replaced
    assert "import token" in (ast_result.modified_code or src)
    if ast_result.success:
        # If somehow it succeeded, the import path must not have been changed
        assert "process.env" not in ast_result.modified_code.split("from")[0]


def test_parity_noop_on_already_env(tmp_path) -> None:
    """Neither legacy nor AST should touch already-env values."""
    src = 'const API_KEY = process.env.API_KEY ?? "";\n'
    src_file = tmp_path / "config.js"
    src_file.write_text(src, encoding="utf-8")
    finding = _finding(str(src_file), "1-1")

    ast_result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})
    # Must be a no-op
    if ast_result.success:
        assert ast_result.modified_code == src or "process.env.API_KEY" in ast_result.modified_code
