"""Deterministic Spring-flavored Java codemods (minimal line edits)."""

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


_SECRET_NAME = re.compile(r"(password|secret|token|apikey|api_key)", re.I)


def apply_hardcoded_secret_java(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Replace `private String secret = "..."` with System.getenv when name hints credentials."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        line = lines[idx]
        m = re.match(
            r"^(\s*)(?:private|public|protected)\s+String\s+(\w+)\s*=\s*\"([^\"]{4,})\"\s*;\s*$",
            line,
        )
        if not m:
            continue
        name = m.group(2)
        if not _SECRET_NAME.search(name):
            continue
        indent = m.group(1)
        env_key = re.sub(r"(.)([A-Z])", r"\1_\2", name).upper()
        lines[idx] = (
            f'{indent}private String {name} = System.getenv("{env_key}") != null ? System.getenv("{env_key}") : "";'
        )
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "hardcoded_secret_java"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_string_secret_field_in_scope"},
    )


def apply_cors_restriction_java(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Replace @CrossOrigin(\"*\") with placeholder property reference."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        line = lines[idx]
        if "@CrossOrigin" not in line or "*" not in line:
            continue
        new_line = re.sub(
            r"@CrossOrigin\s*\(\s*[\"']\s*\*\s*[\"']\s*\)",
            '@CrossOrigin("${CORS_ALLOWED_ORIGINS:http://localhost:8080}")',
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
                metadata={"codemod": "cors_restriction_java"},
            )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_crossorigin_star"},
    )


def apply_missing_auth_spring_java(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert reminder comment above @GetMapping when no PreAuthorize/Secured in nearby lines."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        if not re.search(r"@(GetMapping|PostMapping|PutMapping|DeleteMapping|RequestMapping)\b", lines[idx]):
            continue
        blob = "\n".join(lines[max(0, idx - 5) : idx + 1])
        if "PreAuthorize" in blob or "Secured" in blob or "autofix: secure endpoint" in blob:
            return PatchResult(
                original_code=original,
                modified_code=original,
                diff="",
                success=False,
                metadata={"reason": "auth_annotation_maybe_present"},
            )
        indent = re.match(r"^(\s*)", lines[idx])
        ind = indent.group(1) if indent else ""
        lines.insert(idx, f"{ind}// autofix: secure endpoint (e.g. @PreAuthorize or SecurityFilterChain).")
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "missing_auth_spring_java"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_mapping_in_scope"},
    )


def apply_rate_limit_spring_java(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Comment hint for rate limiting (Bucket4j / gateway)."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        if re.search(r"@(GetMapping|PostMapping)\b", lines[idx]):
            if idx > 0 and "rate" in lines[idx - 1].lower():
                break
            indent = re.match(r"^(\s*)", lines[idx])
            ind = indent.group(1) if indent else ""
            lines.insert(
                idx,
                f"{ind}// autofix: add rate limiting (Bucket4j / API gateway) for abusive traffic.",
            )
            modified = "\n".join(lines)
            if original.endswith("\n"):
                modified += "\n"
            return PatchResult(
                original_code=original,
                modified_code=modified,
                diff=to_unified_diff(original, modified, path.as_posix()),
                success=True,
                metadata={"codemod": "rate_limit_spring_java"},
            )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_mapping_in_scope"},
    )
