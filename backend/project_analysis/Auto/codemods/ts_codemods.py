"""Deterministic TypeScript / NestJS-oriented codemods."""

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


_NEST_METHOD_DECORATOR = re.compile(r"^(\s*)@(Get|Post|Put|Patch|Delete|Options)\s*\(\s*[^\)]*\)\s*$")


def apply_missing_auth_nest_ts(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert reminder comment above a Nest HTTP method decorator when no guard appears nearby."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        line = lines[idx]
        if not _NEST_METHOD_DECORATOR.match(line.strip()):
            continue
        window = "\n".join(lines[max(0, idx - 4) : idx + 1])
        if "UseGuards" in window or "autofix: add AuthGuard" in window:
            return PatchResult(
                original_code=original,
                modified_code=original,
                diff="",
                success=False,
                metadata={"reason": "guard_maybe_present"},
            )
        indent = re.match(r"^(\s*)", line)
        ind = indent.group(1) if indent else ""
        lines.insert(idx, f"{ind}// autofix: add @UseGuards(AuthGuard) or equivalent for this route.")
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "missing_auth_nest_ts"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_nest_route_decorator"},
    )


def apply_cors_restriction_nest_ts(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Replace enableCors({ origin: '*' }) style wildcard when present on one line."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        line = lines[idx]
        if "origin" not in line or "*" not in line:
            continue
        new_line = re.sub(
            r"origin\s*:\s*['\"]\*['\"]",
            'origin: process.env.CORS_ORIGIN?.split(",") ?? []',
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
                metadata={"codemod": "cors_restriction_nest_ts"},
            )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_wildcard_cors"},
    )


def apply_rate_limit_nest_ts(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert comment before first @Controller or @Get in window — rate limiting is usually global module."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        if re.match(r"^\s*@(Controller|Get|Post)\b", lines[idx]):
            if idx > 0 and "throttle" in lines[idx - 1].lower():
                break
            indent = re.match(r"^(\s*)", lines[idx])
            ind = indent.group(1) if indent else ""
            lines.insert(
                idx,
                f"{ind}// autofix: apply @Throttle() or reverse-proxy rate limits for this controller.",
            )
            modified = "\n".join(lines)
            if original.endswith("\n"):
                modified += "\n"
            return PatchResult(
                original_code=original,
                modified_code=modified,
                diff=to_unified_diff(original, modified, path.as_posix()),
                success=True,
                metadata={"codemod": "rate_limit_nest_ts"},
            )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_controller_route_in_scope"},
    )


def apply_idor_simple_ts(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Ownership reminder for TS/Nest services (comment-only)."""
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
        if "resource ownership" in "\n".join(lines[max(0, idx - 2) : idx + 1]):
            return PatchResult(
                original_code=original,
                modified_code=original,
                diff="",
                success=False,
                metadata={"reason": "already_tagged"},
            )
        indent = re.match(r"^(\s*)", lines[idx])
        ind = indent.group(1) if indent else ""
        lines.insert(idx, f"{ind}// autofix: verify tenant/resource ownership (IDOR).")
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "idor_simple_ts"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_anchor"},
    )


def apply_role_based_access_ts(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Comment reminder for RBAC on Nest routes."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        st = lines[idx].strip()
        if not (_NEST_METHOD_DECORATOR.match(st) or st.startswith("@Controller")):
            continue
        blob = "\n".join(lines[max(0, idx - 3) : idx + 1])
        if "Roles(" in blob or "roles guard" in blob.lower():
            return PatchResult(
                original_code=original,
                modified_code=original,
                diff="",
                success=False,
                metadata={"reason": "maybe_has_roles"},
            )
        indent = re.match(r"^(\s*)", lines[idx])
        ind = indent.group(1) if indent else ""
        lines.insert(idx, f"{ind}// autofix: enforce role/permission check (RBAC) for this handler.")
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "role_based_access_ts"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_nest_route"},
    )


def apply_input_type_validation_ts(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert ValidationPipe hint if DTO class body is in scope (comment-only)."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        if "class " in lines[idx] and "Dto" in lines[idx]:
            indent = re.match(r"^(\s*)", lines[idx])
            ind = indent.group(1) if indent else ""
            if idx > 0 and "class-validator" in lines[idx - 1]:
                break
            lines.insert(idx, f"{ind}// autofix: add class-validator decorators (IsString, IsInt, ...) on DTO fields.")
            modified = "\n".join(lines)
            if original.endswith("\n"):
                modified += "\n"
            return PatchResult(
                original_code=original,
                modified_code=modified,
                diff=to_unified_diff(original, modified, path.as_posix()),
                success=True,
                metadata={"codemod": "input_type_validation_ts"},
            )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_dto_class_in_scope"},
    )
