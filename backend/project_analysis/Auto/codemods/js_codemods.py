"""Deterministic Express / Node.js codemods (best-effort, minimal diff)."""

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


def apply_cors_restriction_js(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Replace wildcard CORS origin with env-driven default (single-line edit)."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        line = lines[idx]
        if "origin" not in line.lower() or "*" not in line:
            continue
        new_line = re.sub(
            r"origin\s*:\s*['\"]\*['\"]",
            'origin: process.env.CORS_ORIGIN || ""',
            line,
            count=1,
        )
        if new_line != line:
            lines[idx] = new_line
            modified = "\n".join(lines)
            if original.endswith("\n"):
                modified += "\n"
            return PatchResult(
                original_code=original,
                modified_code=modified,
                diff=to_unified_diff(original, modified, path.as_posix()),
                success=True,
                metadata={"codemod": "cors_restriction_js"},
            )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_wildcard_cors_origin_found"},
    )


def apply_idor_simple_js(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert ownership-check reminder near first substantive line in finding window."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        stripped = lines[idx].strip()
        if not stripped or stripped.startswith("//") or stripped.startswith("*"):
            continue
        if "verify resource ownership" in "\n".join(lines[max(0, idx - 2) : idx + 1]):
            return PatchResult(
                original_code=original,
                modified_code=original,
                diff="",
                success=False,
                metadata={"reason": "already_tagged"},
            )
        indent = re.match(r"^(\s*)", lines[idx])
        ind = indent.group(1) if indent else ""
        lines.insert(idx, f"{ind}// autofix: verify resource ownership before returning data (IDOR).")
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "idor_simple_js"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_anchor_line"},
    )


def apply_rate_limit_express_js(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert a no-op rate-limit middleware stub after imports (minimal; replace with redis limiter in prod)."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    if any("autofix_rate_limit_mw" in ln for ln in lines):
        return PatchResult(
            original_code=original,
            modified_code=original,
            diff="",
            success=False,
            metadata={"reason": "already_present"},
        )
    insert_at = 0
    for i, line in enumerate(lines[:80]):
        stripped = line.strip()
        if stripped.startswith("import ") or stripped.startswith("const ") and "require(" in stripped:
            insert_at = i + 1
            continue
        if stripped and not stripped.startswith("//"):
            break
    stub = [
        "",
        "// autofix: replace with express-rate-limit or gateway throttle",
        "const autofix_rate_limit_mw = (_req, _res, next) => next();",
        "",
    ]
    for offset, sl in enumerate(stub):
        lines.insert(insert_at + offset, sl)
    modified = "\n".join(lines)
    if original.endswith("\n"):
        modified += "\n"
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, path.as_posix()),
        success=modified != original,
        metadata={"codemod": "rate_limit_express_js"},
    )


def apply_https_enforcement_js(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Add comment directive before express() or createServer — TLS usually terminates at proxy."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        if "express()" in lines[idx] or "createServer(" in lines[idx]:
            if idx > 0 and "enforce HTTPS" in lines[idx - 1]:
                break
            indent = re.match(r"^(\s*)", lines[idx])
            ind = indent.group(1) if indent else ""
            lines.insert(idx, f"{ind}// autofix: enforce HTTPS at edge/reverse-proxy; redirect HTTP in production.")
            modified = "\n".join(lines)
            if original.endswith("\n"):
                modified += "\n"
            return PatchResult(
                original_code=original,
                modified_code=modified,
                diff=to_unified_diff(original, modified, path.as_posix()),
                success=True,
                metadata={"codemod": "https_enforcement_js"},
            )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_express_or_server_in_scope"},
    )


def apply_csrf_protection_express_js(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert comment for CSRF (cookie + csurf/csrf npm packages are app-specific)."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        stripped = lines[idx].strip()
        if not stripped or stripped.startswith("//"):
            continue
        indent = re.match(r"^(\s*)", lines[idx])
        ind = indent.group(1) if indent else ""
        lines.insert(idx, f"{ind}// autofix: add CSRF token validation for cookie-session mutations (csrf/csurf).")
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "csrf_express_js"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_anchor_line"},
    )
