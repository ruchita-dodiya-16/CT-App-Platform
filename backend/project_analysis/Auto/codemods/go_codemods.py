"""Deterministic Go (net/http, Gin-style) codemods."""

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


_SECRET_HINT = re.compile(r"(secret|password|token|apikey|apiKey)", re.I)


def apply_hardcoded_secret_go(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Replace `key := "literal"` with os.Getenv when name suggests secret."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    needs_os = False
    for idx in range(win[0], win[1]):
        line = lines[idx]
        m = re.match(
            r"^(\s*)(\w+)\s*:=\s*\"([^\"]{6,})\"\s*$",
            line,
        )
        if not m:
            continue
        name = m.group(2)
        if not _SECRET_HINT.search(name):
            continue
        indent, env_key = m.group(1), name.upper()
        lines[idx] = f'{indent}{name} := os.Getenv("{env_key}")'
        needs_os = True
        break
    else:
        return PatchResult(
            original_code=original,
            modified_code=original,
            diff="",
            success=False,
            metadata={"reason": "no_literal_secret_in_scope"},
        )
    if needs_os and not any(re.match(r'^\s*import\s+"os"\s*$', ln) for ln in lines):
        insert = 0
        for i, ln in enumerate(lines):
            if ln.strip().startswith("import ("):
                insert = i + 1
                break
            if re.match(r"^\s*import\s+\"", ln):
                insert = i + 1
        if insert:
            lines.insert(insert, '\t"os"')
        else:
            lines.insert(0, 'import "os"')
    modified = "\n".join(lines)
    if original.endswith("\n"):
        modified += "\n"
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, path.as_posix()),
        success=True,
        metadata={"codemod": "hardcoded_secret_go"},
    )


def apply_cors_restriction_go(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Annotate wildcard AllowOrigins — replacing slice literals safely requires domain-specific origins."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        line = lines[idx]
        if "AllowOrigins" not in line or "*" not in line:
            continue
        if idx > 0 and "restrict CORS" in lines[idx - 1]:
            return PatchResult(
                original_code=original,
                modified_code=original,
                diff="",
                success=False,
                metadata={"reason": "already_tagged"},
            )
        indent = re.match(r"^(\s*)", line)
        ind = indent.group(1) if indent else ""
        lines.insert(
            idx, f"{ind}// autofix: replace wildcard AllowOrigins with explicit origins or env-driven []string."
        )
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "cors_restriction_go"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_gin_cors_wildcard"},
    )


def apply_https_enforcement_go(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Comment hint near ListenAndServe / TLS configuration."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        if re.search(r"ListenAndServeTLS|ListenAndServe\(", lines[idx]):
            if idx > 0 and ("TLS" in lines[idx - 1] or "https" in lines[idx - 1].lower()):
                return PatchResult(
                    original_code=original,
                    modified_code=original,
                    diff="",
                    success=False,
                    metadata={"reason": "already_tagged"},
                )
            indent = re.match(r"^(\s*)", lines[idx])
            ind = indent.group(1) if indent else ""
            lines.insert(
                idx,
                f"{ind}// autofix: serve HTTPS/TLS in production (reverse-proxy or ListenAndServeTLS).",
            )
            modified = "\n".join(lines)
            if original.endswith("\n"):
                modified += "\n"
            return PatchResult(
                original_code=original,
                modified_code=modified,
                diff=to_unified_diff(original, modified, path.as_posix()),
                success=True,
                metadata={"codemod": "https_enforcement_go"},
            )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_listen_in_scope"},
    )


def apply_rate_limit_go(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert comment above http.HandleFunc or gin route registration."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window(finding, total)
    for idx in range(win[0], win[1]):
        if re.search(r"(HandleFunc|\.GET|\.POST|gin\.Default)", lines[idx]):
            if idx > 0 and "rate limit" in lines[idx - 1].lower():
                break
            indent = re.match(r"^(\s*)", lines[idx])
            ind = indent.group(1) if indent else ""
            lines.insert(idx, f"{ind}// autofix: add per-IP rate limit (e.g. tollbooth, middleware).")
            modified = "\n".join(lines)
            if original.endswith("\n"):
                modified += "\n"
            return PatchResult(
                original_code=original,
                modified_code=modified,
                diff=to_unified_diff(original, modified, path.as_posix()),
                success=True,
                metadata={"codemod": "rate_limit_go"},
            )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_handler_in_scope"},
    )
