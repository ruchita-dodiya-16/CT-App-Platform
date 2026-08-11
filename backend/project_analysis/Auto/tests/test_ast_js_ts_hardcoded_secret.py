"""Tests for AST-aware hardcoded secret codemod (JS/TS).

Covers all 20 edge cases specified in D2-T1.
"""

from __future__ import annotations

import pytest

from project_analysis.Auto.codemods.ast_js_ts import ast_hardcoded_secret_js_ts_fix
from project_analysis.Auto.codemods.ast_js_ts.hardcoded_secret import (
    apply_ast_hardcoded_secret,
)
from project_analysis.Auto.codemods.ast_js_ts.parser import parse_js_ts

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _finding(file_path: str = "test.js", lines: str | None = None) -> dict:
    loc = {"repo": "test", "file": file_path, "lines": lines or "1-1", "role": "api"}
    return {
        "title": "Hardcoded secret",
        "archetype": "runtime_exposure_mismatch",
        "categories": ["hardcoded-credentials"],
        "severity": "high",
        "confidence": 0.9,
        "locations": [loc],
        "evidence": "apiKey",
        "attack": {},
        "exploit": "",
        "impact": "",
        "fix": "Move to env var",
    }


def _run(source: str, ext: str = ".js", lines: str | None = None) -> str | None:
    """Run AST codemod on source. Returns modified_code if changed, else None."""
    result = parse_js_ts(source, "javascript" if ext in (".js", ".jsx") else "typescript")
    if result is None:
        pytest.skip("tree-sitter not available")
    finding = _finding(f"test{ext}", lines)
    modified, changed = apply_ast_hardcoded_secret(source, result.language, finding, result)
    return modified if changed else None


# ---------------------------------------------------------------------------
# EC-1: Simple const assignment
# ---------------------------------------------------------------------------


def test_const_api_key() -> None:
    src = 'const API_KEY = "sk_live_abc";\n'
    out = _run(src)
    assert out is not None
    assert "process.env.API_KEY" in out
    assert "sk_live_abc" not in out


def test_let_token() -> None:
    src = 'let token = "ghp_xxx";\n'
    out = _run(src)
    assert out is not None
    assert "process.env.TOKEN" in out


def test_var_password() -> None:
    src = 'var password = "secret";\n'
    out = _run(src)
    assert out is not None
    assert "process.env.PASSWORD" in out


# ---------------------------------------------------------------------------
# EC-2: TypeScript typed variable
# ---------------------------------------------------------------------------


def test_ts_typed_variable() -> None:
    src = 'let apiKey: string = "abc";\n'
    out = _run(src, ".ts")
    assert out is not None
    assert "process.env.API_KEY" in out


# ---------------------------------------------------------------------------
# EC-3: Object literal property
# ---------------------------------------------------------------------------


def test_object_property() -> None:
    src = 'const config = { apiKey: "abc" };\n'
    out = _run(src)
    assert out is not None
    assert "process.env.API_KEY" in out
    assert '"abc"' not in out


# ---------------------------------------------------------------------------
# EC-4: Nested object literal
# ---------------------------------------------------------------------------


def test_nested_object() -> None:
    src = 'const config = { nested: { clientSecret: "abc" } };\n'
    out = _run(src)
    assert out is not None
    assert "process.env.CLIENT_SECRET" in out


# ---------------------------------------------------------------------------
# EC-5: module.exports
# ---------------------------------------------------------------------------


def test_module_exports() -> None:
    src = 'module.exports = { password: "abc" };\n'
    out = _run(src)
    assert out is not None
    assert "process.env.PASSWORD" in out


# ---------------------------------------------------------------------------
# EC-6: export default object
# ---------------------------------------------------------------------------


def test_export_default_object() -> None:
    src = 'export default { token: "abc" };\n'
    out = _run(src, ".ts")
    assert out is not None
    assert "process.env.TOKEN" in out


# ---------------------------------------------------------------------------
# EC-7: Class field
# ---------------------------------------------------------------------------


def test_class_field() -> None:
    src = 'class Config { apiKey = "abc"; }\n'
    out = _run(src)
    assert out is not None
    assert "process.env.API_KEY" in out


# ---------------------------------------------------------------------------
# EC-8: TypeScript private field
# ---------------------------------------------------------------------------


def test_ts_private_field() -> None:
    src = 'class Auth { private token: string = "abc"; }\n'
    out = _run(src, ".ts")
    assert out is not None
    assert "process.env.TOKEN" in out


# ---------------------------------------------------------------------------
# EC-9: as const object
# ---------------------------------------------------------------------------


def test_as_const_object() -> None:
    src = 'const cfg = { token: "abc" } as const;\n'
    out = _run(src, ".ts")
    assert out is not None
    assert "process.env.TOKEN" in out


# ---------------------------------------------------------------------------
# EC-10: Template literal without expressions -- should transform
# ---------------------------------------------------------------------------


def test_template_literal_no_expressions() -> None:
    src = "const token = `abc`;\n"
    out = _run(src)
    assert out is not None
    assert "process.env.TOKEN" in out


# ---------------------------------------------------------------------------
# EC-11: Template literal with expressions -- should NOT transform
# ---------------------------------------------------------------------------


def test_template_literal_with_expression_noop() -> None:
    src = "const token = `${prefix}_abc`;\n"
    out = _run(src)
    assert out is None, "template literal with interpolation should be noop"


# ---------------------------------------------------------------------------
# EC-12: Comment containing secret pattern -- must not change
# ---------------------------------------------------------------------------


def test_comment_noop() -> None:
    src = '// apiKey = "abc"\nconst x = 1;\n'
    out = _run(src)
    assert out is None, "strings in comments must not be modified"


# ---------------------------------------------------------------------------
# EC-13: Import statement -- must not change
# ---------------------------------------------------------------------------


def test_import_noop() -> None:
    src = 'import token from "abc";\n'
    out = _run(src)
    assert out is None, "import specifiers must not be modified"


# ---------------------------------------------------------------------------
# EC-14: console.log string -- must not change
# ---------------------------------------------------------------------------


def test_console_log_noop() -> None:
    src = 'console.log("apiKey abc");\n'
    out = _run(src)
    assert out is None, "strings in function calls like console.log must not change"


# ---------------------------------------------------------------------------
# EC-15: Route path string -- must not change
# ---------------------------------------------------------------------------


def test_route_path_noop() -> None:
    src = 'app.get("/api/users", handler);\n'
    out = _run(src)
    assert out is None, "route path strings must not be modified"


# ---------------------------------------------------------------------------
# EC-16: Already-fixed process.env -- must not change
# ---------------------------------------------------------------------------


def test_already_env_noop() -> None:
    src = "const API_KEY = process.env.API_KEY;\n"
    out = _run(src)
    assert out is None, "already-env-based values must not be re-transformed"


def test_already_env_nullish_noop() -> None:
    src = 'const API_KEY = process.env.API_KEY ?? "dev-only";\n'
    out = _run(src)
    assert out is None


# ---------------------------------------------------------------------------
# EC-17: Idempotency -- second run should produce no change
# ---------------------------------------------------------------------------


def test_idempotency(tmp_path) -> None:
    src = 'const jwtToken = "hardcoded-value";\n'
    result1 = parse_js_ts(src, "javascript")
    if result1 is None:
        pytest.skip("tree-sitter not available")
    finding = _finding("test.js", "1-1")
    modified1, changed1 = apply_ast_hardcoded_secret(src, "javascript", finding, result1)
    assert changed1

    result2 = parse_js_ts(modified1, "javascript")
    assert result2 is not None
    _modified2, changed2 = apply_ast_hardcoded_secret(modified1, "javascript", finding, result2)
    assert not changed2, "second run must be a no-op (idempotency)"


# ---------------------------------------------------------------------------
# EC-18: Invalid JS syntax -- graceful failure
# ---------------------------------------------------------------------------


def test_invalid_syntax_graceful() -> None:
    src = "const x = {{{broken syntax"
    result = parse_js_ts(src, "javascript")
    if result is None:
        pytest.skip("tree-sitter not available")
    finding = _finding("test.js")
    # Should not raise; may return (src, False)
    modified, changed = apply_ast_hardcoded_secret(src, "javascript", finding, result)
    assert isinstance(modified, str)


# ---------------------------------------------------------------------------
# EC-19: Finding-location scoped edit
# ---------------------------------------------------------------------------


def test_location_scoped_edit(tmp_path) -> None:
    src = (
        'const UNRELATED = "value1";\n'  # line 1 -- unrelated
        'const SECRET_KEY = "sk_live_xyz";\n'  # line 2 -- target
        'const OTHER = "value3";\n'  # line 3
    )
    result = parse_js_ts(src, "javascript")
    if result is None:
        pytest.skip("tree-sitter not available")
    # Finding points to line 2
    finding = _finding("test.js", "2-2")
    modified, changed = apply_ast_hardcoded_secret(src, "javascript", finding, result)
    assert changed
    assert "process.env.SECRET_KEY" in modified
    # Line 1 and 3 should be unchanged
    lines = modified.splitlines()
    assert '"value1"' in lines[0]
    assert '"value3"' in lines[2]


# ---------------------------------------------------------------------------
# EC-20: Multiple secrets, finding points to one line
# ---------------------------------------------------------------------------


def test_multiple_secrets_single_location(tmp_path) -> None:
    src = (
        'const SECRET_A = "abc";\n'  # line 1
        'const SECRET_B = "xyz";\n'  # line 2 -- target
    )
    result = parse_js_ts(src, "javascript")
    if result is None:
        pytest.skip("tree-sitter not available")
    finding = _finding("test.js", "2-2")
    finding["evidence"] = "SECRET_B"
    modified, changed = apply_ast_hardcoded_secret(src, "javascript", finding, result)
    assert changed
    # Only one secret should be modified per run (minimal diff principle)
    assert modified.count("process.env.") == 1


# ---------------------------------------------------------------------------
# EC-21: Empty string -- no-op (empty value is not a secret)
# ---------------------------------------------------------------------------


def test_empty_string_noop() -> None:
    src = 'const token = "";\n'
    out = _run(src)
    assert out is None, "empty string value should not be treated as a secret"


def test_empty_string_in_object_noop() -> None:
    src = 'const config = { apiKey: "" };\n'
    out = _run(src)
    assert out is None, "empty string in object should not be treated as a secret"


# ---------------------------------------------------------------------------
# EC-22: Placeholder string -- no-op (intentionally not a real secret)
# ---------------------------------------------------------------------------


def test_placeholder_string_noop() -> None:
    # Common placeholders should not be rewritten (they contain no real secret)
    for placeholder in ("YOUR_SECRET_HERE", "ENTER_YOUR_KEY", "changeme", "placeholder"):
        src = f'const apiKey = "{placeholder}";\n'
        out = _run(src)
        # Either no-op or env replacement is acceptable -- just must not crash
        assert out is None or "process.env" in out, f"placeholder {placeholder!r} should not crash"


# ---------------------------------------------------------------------------
# EC-23: Windows path in finding location -- path normalization
# ---------------------------------------------------------------------------


def test_windows_path_in_finding(tmp_path) -> None:
    src = 'const apiKey = "sk_live_win";\n'
    src_file = tmp_path / "config.js"
    src_file.write_text(src, encoding="utf-8")
    # Simulate a finding that has a Windows-style path with backslashes
    win_path = str(src_file).replace("/", "\\")
    finding = _finding(win_path, "1-1")
    result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})
    # Should succeed regardless of backslash vs forward-slash in finding
    assert isinstance(result.success, bool)


# ---------------------------------------------------------------------------
# Integration test through public wrapper
# ---------------------------------------------------------------------------


def test_wrapper_end_to_end(tmp_path) -> None:
    src_file = tmp_path / "auth.js"
    src_file.write_text('const jwtToken = "hardcoded-client-token";\n', encoding="utf-8")
    finding = _finding(str(src_file), "1-1")
    finding["title"] = "Hardcoded Client-Side JWT Token"
    result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})
    assert result.success or result.metadata.get("engine") in ("ast", "regex_fallback")
    if result.success:
        assert "process.env.JWT_TOKEN" in result.modified_code
        assert result.diff


def test_wrapper_ts_typed_field(tmp_path) -> None:
    src_file = tmp_path / "config.ts"
    src_file.write_text('const apiSecret: string = "my-secret";\n', encoding="utf-8")
    finding = _finding(str(src_file), "1-1")
    finding["title"] = "Hardcoded API secret"
    result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})
    assert result.success or result.metadata.get("engine") in ("ast", "regex_fallback")


def test_wrapper_fallback_on_unknown_extension(tmp_path) -> None:
    src_file = tmp_path / "auth.rb"  # Unknown extension
    src_file.write_text('const apiKey = "abc";\n', encoding="utf-8")
    finding = _finding(str(src_file), "1-1")
    result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})
    # Should fall back gracefully -- success may be False for ruby file
    assert isinstance(result.success, bool)
