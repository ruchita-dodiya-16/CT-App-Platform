"""Post-patch safety validation for JS/TS AST codemods.

All checks are local (no LLM, no network, no subprocess beyond optional node --check).
Mirrors the constraints in validators/patch_safety.py:
  - max 25 removed lines
  - changes within finding location window (+/-80 lines)

Additional checks specific to AST codemods:
  - syntax after patch (tree-sitter ERROR nodes)
  - idempotency
  - no full-file rewrite
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

from ..base import PatchResult

# ---------------------------------------------------------------------------
# Safety result
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SafetyResult:
    passed: bool
    reason: str = ""

    @staticmethod
    def ok() -> "SafetyResult":
        return SafetyResult(passed=True)

    @staticmethod
    def fail(reason: str) -> "SafetyResult":
        return SafetyResult(passed=False, reason=reason)


# ---------------------------------------------------------------------------
# Max diff lines
# ---------------------------------------------------------------------------

_MAX_REMOVED_LINES = 25


def validate_max_diff_lines(diff: str, max_removed: int = _MAX_REMOVED_LINES) -> SafetyResult:
    """Fail if the diff removes more than max_removed lines."""
    if not diff.strip():
        return SafetyResult.ok()
    removed = sum(1 for line in diff.splitlines() if line.startswith("-") and not line.startswith("---"))
    if removed > max_removed:
        return SafetyResult.fail(f"diff removes {removed} lines, exceeds cap of {max_removed}")
    return SafetyResult.ok()


# ---------------------------------------------------------------------------
# Syntax validation via tree-sitter (no subprocess)
# ---------------------------------------------------------------------------


def validate_syntax_after_patch(modified_source: str, language: str) -> SafetyResult:
    """Re-parse modified source with tree-sitter; fail if ERROR nodes exist.

    Falls back to 'pass' if tree-sitter is not installed (graceful degradation).
    """
    try:
        from .parser import parse_js_ts
    except ImportError:
        return SafetyResult.ok()

    result = parse_js_ts(modified_source, language)
    if result is None:
        # tree-sitter not available; treat as pass
        return SafetyResult.ok()
    if result.has_errors:
        error_info = f"error_ranges={result.error_ranges[:3]}"
        return SafetyResult.fail(f"modified source has parse errors: {error_info}")
    return SafetyResult.ok()


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


def validate_idempotency(
    codemod_fn: Callable[..., PatchResult],
    file_path: str,
    finding: dict[str, Any],
    context: dict[str, Any],
    first_result: PatchResult,
) -> SafetyResult:
    """Apply codemod a second time on the output of the first run.

    The second run must either produce no change or return success=False.
    Uses a temporary file to avoid touching the original.
    """
    import tempfile
    from pathlib import Path

    if not first_result.success:
        return SafetyResult.ok()

    modified = first_result.modified_code
    suffix = Path(file_path).suffix
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=suffix,
            encoding="utf-8",
            delete=False,
        ) as tmp:
            tmp.write(modified)
            tmp_path = tmp.name

        second_result = codemod_fn(tmp_path, finding, context)
        if second_result.success and second_result.modified_code != modified:
            return SafetyResult.fail("codemod is not idempotent: second application produced a change")
        return SafetyResult.ok()
    except Exception as exc:
        return SafetyResult.fail(f"idempotency check raised exception: {exc}")
    finally:
        try:
            import os

            os.unlink(tmp_path)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Location-scoped change validation
# ---------------------------------------------------------------------------

_FINDING_WINDOW_BUFFER = 80  # lines on each side -- matches patch_safety.py


def validate_no_unrelated_changes(
    diff: str,
    finding: dict[str, Any],
) -> SafetyResult:
    """Verify all changed lines are within the finding location window.

    If no location is present, skip this check (allow any line).
    Mirrors run_patch_safety_validation in validators/patch_safety.py.
    """
    from project_analysis.Auto.finding_utils import primary_location_lines

    location = primary_location_lines(finding)
    if location is None:
        return SafetyResult.ok()

    start_line, end_line = location
    allowed_start = max(1, start_line - _FINDING_WINDOW_BUFFER)
    allowed_end = end_line + _FINDING_WINDOW_BUFFER

    changed_lines = _extract_changed_old_lines(diff)
    outside = [ln for ln in changed_lines if ln < allowed_start or ln > allowed_end]
    if outside:
        return SafetyResult.fail(f"changes outside finding window [{allowed_start},{allowed_end}]: lines {outside[:5]}")
    return SafetyResult.ok()


def _extract_changed_old_lines(diff: str) -> list[int]:
    """Extract old-file line numbers that were modified in the diff."""
    lines: list[int] = []
    current_old_line = 0
    for line in diff.splitlines():
        if line.startswith("@@"):
            m = re.match(r"@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@", line)
            if m:
                current_old_line = int(m.group(1))
        elif line.startswith("---") or line.startswith("+++"):
            continue
        elif line.startswith("-"):
            lines.append(current_old_line)
            current_old_line += 1
        elif line.startswith("+"):
            pass  # insertion only -- no old line consumed
        else:
            current_old_line += 1
    return lines


# ---------------------------------------------------------------------------
# No full-file rewrite guard
# ---------------------------------------------------------------------------

_MAX_REWRITE_FRACTION = 0.5  # if more than 50% of lines changed, likely a rewrite


def validate_no_full_file_rewrite(
    original: str,
    modified: str,
) -> SafetyResult:
    """Fail if more than 50% of lines differ (crude rewrite guard)."""
    orig_lines = original.splitlines()
    if not orig_lines:
        return SafetyResult.ok()
    mod_lines = modified.splitlines()
    changes = sum(1 for a, b in zip(orig_lines, mod_lines) if a != b)
    changes += abs(len(orig_lines) - len(mod_lines))
    fraction = changes / max(len(orig_lines), 1)
    if fraction > _MAX_REWRITE_FRACTION:
        return SafetyResult.fail(f"patch changes {fraction:.0%} of lines; looks like a full rewrite")
    return SafetyResult.ok()


# ---------------------------------------------------------------------------
# Combined validation entry point
# ---------------------------------------------------------------------------


def validate_patch(
    original: str,
    modified: str,
    diff: str,
    language: str,
    finding: dict[str, Any],
) -> SafetyResult:
    """Run all safety checks in order. Return first failure or ok."""
    checks = [
        validate_max_diff_lines(diff),
        validate_syntax_after_patch(modified, language),
        validate_no_unrelated_changes(diff, finding),
        validate_no_full_file_rewrite(original, modified),
    ]
    for check in checks:
        if not check.passed:
            return check
    return SafetyResult.ok()
