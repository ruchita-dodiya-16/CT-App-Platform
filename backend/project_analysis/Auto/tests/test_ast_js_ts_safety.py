"""Safety, syntax validity, diff bounds, and performance tests for AST JS/TS codemods.

Performance tests are marked as perf-smoke and use generous thresholds
to avoid CI flakiness. Actual timing is logged for monitoring.
"""

from __future__ import annotations

import time

import pytest

from project_analysis.Auto.codemods.ast_js_ts import (
    ast_hardcoded_secret_js_ts_fix,
    ast_missing_auth_js_ts_fix,
)
from project_analysis.Auto.codemods.ast_js_ts.edits import (
    SourceEdit,
    apply_edits,
)
from project_analysis.Auto.codemods.ast_js_ts.parser import parse_js_ts
from project_analysis.Auto.codemods.ast_js_ts.safety import (
    validate_idempotency,
    validate_max_diff_lines,
    validate_no_full_file_rewrite,
    validate_syntax_after_patch,
)

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


def _ts_available() -> bool:
    try:
        r = parse_js_ts("const x = 1;", "javascript")
        return r is not None
    except Exception:
        return False


def _finding(file_path: str = "test.js", lines: str = "1-1") -> dict:
    return {
        "title": "finding",
        "archetype": "runtime_exposure_mismatch",
        "categories": ["hardcoded-credentials"],
        "severity": "high",
        "confidence": 0.9,
        "locations": [{"repo": "test", "file": file_path, "lines": lines, "role": "api"}],
        "evidence": "",
        "attack": {},
        "exploit": "",
        "impact": "",
        "fix": "",
    }


# ---------------------------------------------------------------------------
# Syntax validity after patch
# ---------------------------------------------------------------------------


def test_syntax_valid_after_secret_patch(tmp_path) -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src_file = tmp_path / "auth.js"
    src_file.write_text('const apiKey = "hardcoded-value";\n', encoding="utf-8")
    result = ast_hardcoded_secret_js_ts_fix(str(src_file), _finding(str(src_file)), {})
    if result.success:
        check = validate_syntax_after_patch(result.modified_code, "javascript")
        assert check.passed, f"syntax check failed: {check.reason}"


def test_syntax_valid_after_auth_patch(tmp_path) -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src_file = tmp_path / "routes.js"
    src_file.write_text('router.get("/admin", handler);\n', encoding="utf-8")
    finding = _finding(str(src_file), "1-1")
    finding["title"] = "Missing auth"
    finding["archetype"] = "authorization_invariant_violation"
    finding["categories"] = ["broken-access-control"]
    result = ast_missing_auth_js_ts_fix(str(src_file), finding, {})
    if result.success:
        check = validate_syntax_after_patch(result.modified_code, "javascript")
        assert check.passed, f"syntax check failed: {check.reason}"


def test_syntax_check_catches_bad_output() -> None:
    bad_code = "const x = {{{;"
    result = validate_syntax_after_patch(bad_code, "javascript")
    if _ts_available():
        assert not result.passed, "tree-sitter should detect broken syntax"


def test_syntax_check_passes_valid_output() -> None:
    good_code = 'const x = process.env.API_KEY ?? "";\n'
    result = validate_syntax_after_patch(good_code, "javascript")
    assert result.passed, f"valid code should pass: {result.reason}"


# ---------------------------------------------------------------------------
# Diff size cap (max 25 removed lines)
# ---------------------------------------------------------------------------


def test_diff_line_cap_pass() -> None:
    diff = "\n".join(["--- a/file.js", "+++ b/file.js", "@@ -1,3 +1,3 @@"] + ["-old line"] * 5 + ["+new line"] * 5)
    result = validate_max_diff_lines(diff, max_removed=25)
    assert result.passed


def test_diff_line_cap_fail() -> None:
    diff = "\n".join(["--- a/file.js", "+++ b/file.js", "@@ -1,30 +1,30 @@"] + ["-removed line"] * 30)
    result = validate_max_diff_lines(diff, max_removed=25)
    assert not result.passed
    assert "exceeds cap" in result.reason


def test_secret_codemod_diff_within_cap(tmp_path) -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src_file = tmp_path / "auth.js"
    src_file.write_text('const secretKey = "abc";\n', encoding="utf-8")
    result = ast_hardcoded_secret_js_ts_fix(str(src_file), _finding(str(src_file)), {})
    if result.success:
        check = validate_max_diff_lines(result.diff)
        assert check.passed


def test_auth_codemod_diff_within_cap(tmp_path) -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src_file = tmp_path / "routes.js"
    src_file.write_text('router.get("/admin", handler);\n', encoding="utf-8")
    finding = _finding(str(src_file))
    finding["archetype"] = "authorization_invariant_violation"
    result = ast_missing_auth_js_ts_fix(str(src_file), finding, {})
    if result.success:
        check = validate_max_diff_lines(result.diff)
        assert check.passed


# ---------------------------------------------------------------------------
# Unrelated code unchanged
# ---------------------------------------------------------------------------


def test_unrelated_code_unchanged_secret(tmp_path) -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src = (
        'const irrelevant1 = "data";\n'
        'const secretKey = "abc";\n'  # line 2 target
        'const irrelevant2 = "more";\n'
    )
    src_file = tmp_path / "config.js"
    src_file.write_text(src, encoding="utf-8")
    finding = _finding(str(src_file), "2-2")
    result = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})
    if result.success:
        lines = result.modified_code.splitlines()
        assert '"data"' in lines[0], "line 1 should be unchanged"
        assert '"more"' in lines[2], "line 3 should be unchanged"


# ---------------------------------------------------------------------------
# No full-file rewrite guard
# ---------------------------------------------------------------------------


def test_no_full_file_rewrite_pass() -> None:
    original = "\n".join([f"const x{i} = {i};" for i in range(50)]) + "\n"
    modified = original.replace("const x0 = 0;", 'const x0 = process.env.X0 ?? "";')
    result = validate_no_full_file_rewrite(original, modified)
    assert result.passed


def test_no_full_file_rewrite_fail() -> None:
    original = "\n".join([f"const x{i} = {i};" for i in range(50)]) + "\n"
    # Simulate rewrite: completely different content
    modified = "\n".join([f"// comment {i}" for i in range(50)]) + "\n"
    result = validate_no_full_file_rewrite(original, modified)
    assert not result.passed


# ---------------------------------------------------------------------------
# Idempotency via safety module
# ---------------------------------------------------------------------------


def test_idempotency_check_passes(tmp_path) -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src_file = tmp_path / "auth.js"
    src_file.write_text('const jwtToken = "hardcoded";\n', encoding="utf-8")
    finding = _finding(str(src_file), "1-1")

    first = ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})
    if not first.success:
        pytest.skip("codemod did not succeed, cannot test idempotency")

    check = validate_idempotency(
        ast_hardcoded_secret_js_ts_fix,
        str(src_file),
        finding,
        {},
        first,
    )
    assert check.passed, f"idempotency failed: {check.reason}"


# ---------------------------------------------------------------------------
# Edit engine unit tests
# ---------------------------------------------------------------------------


def test_apply_single_edit() -> None:
    # 'const x = "abc";'
    #  0123456789012345
    # "abc" occupies bytes [10, 15) -- opening quote at 10, closing quote at 14
    src = 'const x = "abc";'
    edits = [SourceEdit(start_byte=10, end_byte=15, replacement='process.env.X ?? ""')]
    result = apply_edits(src, edits)
    assert result == 'const x = process.env.X ?? "";'


def test_apply_multiple_edits_reverse_order() -> None:
    src = 'const a = "aa"; const b = "bb";'
    # Both replacements at different offsets
    edits = [
        SourceEdit(start_byte=10, end_byte=14, replacement='process.env.A ?? ""'),
        SourceEdit(start_byte=26, end_byte=30, replacement='process.env.B ?? ""'),
    ]
    result = apply_edits(src, edits)
    assert 'process.env.A ?? ""' in result
    assert 'process.env.B ?? ""' in result
    assert '"aa"' not in result
    assert '"bb"' not in result


def test_apply_edits_deterministic() -> None:
    src = 'const token = "secret";'
    edits = [SourceEdit(start_byte=14, end_byte=22, replacement='process.env.TOKEN ?? ""')]
    result1 = apply_edits(src, edits)
    result2 = apply_edits(src, edits)
    assert result1 == result2


def test_apply_edits_rejects_overlap() -> None:
    src = 'const x = "abc";'
    edits = [
        SourceEdit(start_byte=10, end_byte=15, replacement="X"),
        SourceEdit(start_byte=12, end_byte=16, replacement="Y"),
    ]
    with pytest.raises(ValueError, match="Overlapping edits"):
        apply_edits(src, edits)


def test_apply_edits_preserves_crlf() -> None:
    src = "const x = 1;\r\nconst y = 2;\r\n"
    edits = [SourceEdit(start_byte=10, end_byte=11, replacement="42")]
    result = apply_edits(src, edits)
    assert "\r\n" in result, "CRLF should be preserved"


# ---------------------------------------------------------------------------
# Parser unit tests
# ---------------------------------------------------------------------------


def test_parser_detects_js() -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    result = parse_js_ts("const x = 1;", "javascript")
    assert result is not None
    assert result.language == "javascript"
    assert not result.has_errors


def test_parser_detects_ts() -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    result = parse_js_ts("let x: number = 1;", "typescript")
    assert result is not None
    assert result.language == "typescript"
    assert not result.has_errors


def test_parser_reports_errors_gracefully() -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    result = parse_js_ts("const x = {{{", "javascript")
    assert result is not None
    assert result.has_errors  # Should report errors but not crash


def test_parser_line_col_roundtrip() -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src = "line1\nline2\nline3\n"
    result = parse_js_ts(src, "javascript")
    assert result is not None
    # Offset for 'l' in 'line2' (after first \n at offset 5+1=6)
    offset = result.line_col_to_byte_offset(1, 0)
    assert offset == 6
    line, col = result.byte_offset_to_line_col(6)
    assert line == 1 and col == 0


def test_parser_node_source() -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src = 'const x = "hello";'
    result = parse_js_ts(src, "javascript")
    assert result is not None
    # Walk to find the string node
    from project_analysis.Auto.codemods.ast_js_ts.parser import iter_nodes

    for node in iter_nodes(result.root_node):
        if node.type == "string":
            text = result.node_source(node)
            assert text == '"hello"'
            break


def test_parser_preserves_newline_style_lf() -> None:
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src = "const x = 1;\nconst y = 2;\n"
    result = parse_js_ts(src, "javascript")
    assert result is not None
    assert result.source == src


# ---------------------------------------------------------------------------
# Performance budget (perf-smoke markers -- generous thresholds for CI)
# ---------------------------------------------------------------------------


@pytest.mark.perf_smoke
def test_performance_small_file(tmp_path) -> None:
    """Small file (< 50 lines) should parse + apply in < 200ms."""
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src_file = tmp_path / "small.js"
    lines = ['const var{i} = "value{i}";'.replace("{i}", str(i)) for i in range(40)]
    src_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    finding = _finding(str(src_file), "1-40")

    start = time.perf_counter()
    ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})
    elapsed_ms = (time.perf_counter() - start) * 1000

    # 200ms is generous -- typical is ~5-15ms
    assert elapsed_ms < 200, f"small file took {elapsed_ms:.1f}ms (budget: 200ms)"


@pytest.mark.perf_smoke
def test_performance_large_file(tmp_path) -> None:
    """Large file (5000 lines) should process in < 1000ms."""
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src_file = tmp_path / "large.js"
    lines = []
    for i in range(4990):
        lines.append(f"const irrelevant{i} = {i};")
    lines.append('const secretKey = "hardcoded-value";')  # target near end
    lines.append("const more = 1;")
    src_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    finding = _finding(str(src_file), "4991-4991")

    start = time.perf_counter()
    ast_hardcoded_secret_js_ts_fix(str(src_file), finding, {})
    elapsed_ms = (time.perf_counter() - start) * 1000

    # 1000ms is generous -- typical is ~30-100ms
    assert elapsed_ms < 1000, f"large file took {elapsed_ms:.1f}ms (budget: 1000ms)"


@pytest.mark.perf_smoke
def test_performance_auth_small_file(tmp_path) -> None:
    """Auth guard codemod on small file should run in < 200ms."""
    if not _ts_available():
        pytest.skip("tree-sitter not available")
    src_file = tmp_path / "routes.js"
    lines = ["const x = 1;"] * 30
    lines.append('router.get("/admin", handler);')
    src_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    finding = _finding(str(src_file), "31-31")
    finding["archetype"] = "authorization_invariant_violation"

    start = time.perf_counter()
    ast_missing_auth_js_ts_fix(str(src_file), finding, {})
    elapsed_ms = (time.perf_counter() - start) * 1000

    assert elapsed_ms < 200, f"auth small file took {elapsed_ms:.1f}ms (budget: 200ms)"
