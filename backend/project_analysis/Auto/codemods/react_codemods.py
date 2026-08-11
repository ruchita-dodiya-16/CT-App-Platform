"""Deterministic React / TSX codemods (XSS and token storage hints)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from project_analysis.Auto.finding_utils import primary_location_lines

from .base import PatchResult, read_source, to_unified_diff


def _line_window(finding: dict[str, Any], total: int) -> tuple[int, int]:
    parsed = primary_location_lines(finding)
    if parsed is None:
        return (0, total)
    start_ln, end_ln = parsed
    return (max(0, start_ln - 6), min(total, end_ln + 5))


def apply_xss_prevention_react_tsx(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert JSX comment line above dangerouslySetInnerHTML usage."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        if "dangerouslySetInnerHTML" not in lines[idx]:
            continue
        if idx > 0 and "sanitize HTML" in lines[idx - 1]:
            return PatchResult(
                original_code=original,
                modified_code=original,
                diff="",
                success=False,
                metadata={"reason": "already_tagged"},
            )
        indent = re.match(r"^(\s*)", lines[idx])
        ind = indent.group(1) if indent else ""
        lines.insert(idx, f"{ind}{{/* autofix: sanitize HTML before dangerouslySetInnerHTML (XSS). */}}")
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "xss_prevention_react"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_dangerously_set_inner_html"},
    )


_LOCAL_TOKEN = re.compile(
    r"localStorage\.setItem\s*\(\s*['\"]token['\"]\s*,",
)


def apply_insecure_localstorage_token_react(
    file_path: str, finding: dict[str, Any], context: dict[str, Any]
) -> PatchResult:
    """Same remediation as generic JS: comment out insecure storage line with rationale."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        line = lines[idx]
        if not _LOCAL_TOKEN.search(line):
            continue
        indent = re.match(r"^(\s*)", line)
        ind = indent.group(1) if indent else ""
        lines[idx] = f"{ind}// autofix: avoid storing tokens in localStorage (XSS); prefer httpOnly cookie session."
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "insecure_localstorage_token_react"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_localstorage_token_line"},
    )
