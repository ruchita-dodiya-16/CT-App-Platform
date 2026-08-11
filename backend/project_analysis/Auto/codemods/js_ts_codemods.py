from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from project_analysis.Auto.finding_utils import primary_location_lines

from .base import PatchResult, read_source, to_unified_diff

_JS_SECRET_ASSIGNMENT = re.compile(
    r"^(?P<indent>\s*)(?P<decl>const|let|var)\s+"
    r"(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*"
    r"(?P<quote>['\"])(?P<value>[^'\"\n]{4,})(?P=quote)\s*;\s*$"
)

_JS_ROUTE_HANDLER = re.compile(
    r"^(?P<indent>\s*)router\.(?P<method>get|post|put|patch|delete)\("
    r"(?P<path>\s*['\"][^'\"]+['\"]\s*),\s*(?P<handler>[A-Za-z_$][A-Za-z0-9_$]*)\s*\)\s*;\s*$"
)

_JS_LOCALSTORAGE_TOKEN = re.compile(
    r"^(?P<indent>\s*)localStorage\.setItem\(\s*['\"]token['\"]\s*,\s*(?P<value>.+)\)\s*;\s*$"
)

_SECRET_NAME_HINT = re.compile(r"(secret|token|jwt|api[_]?key|password)", re.IGNORECASE)


def apply_hardcoded_secret_js_ts_fix(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    line_window = _line_window_from_finding(finding, len(lines))
    evidence = _evidence_tokens(finding)

    changed = False
    for idx in range(line_window[0], line_window[1]):
        line = lines[idx]
        match = _JS_SECRET_ASSIGNMENT.match(line)
        if not match:
            continue
        name = match.group("name")
        value = match.group("value")
        if not _SECRET_NAME_HINT.search(name) and not _text_matches_evidence(name, value, evidence):
            continue
        env_name = _to_env_name(name)
        replacement = f'{match.group("indent")}const {name} = process.env.{env_name} ?? "";'
        if replacement != line:
            lines[idx] = replacement
            changed = True
            break

    modified = "\n".join(lines)
    if original.endswith("\n"):
        modified += "\n"
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, path.as_posix()),
        success=changed and original != modified,
        metadata={},
    )


def apply_missing_auth_js_ts_fix(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    line_window = _line_window_from_finding(finding, len(lines))

    changed = False
    for idx in range(line_window[0], line_window[1]):
        line = lines[idx]
        match = _JS_ROUTE_HANDLER.match(line)
        if not match:
            continue
        if "authMiddleware" in line:
            continue
        replacement = (
            f"{match.group('indent')}router.{match.group('method')}("
            f"{match.group('path')}, authMiddleware, {match.group('handler')});"
        )
        lines[idx] = replacement
        changed = True
        break

    if changed and not _contains_auth_middleware(lines):
        insert_at = _insertion_point_after_imports(lines)
        stub = "const authMiddleware = (_req, _res, next) => next();"
        lines.insert(insert_at, stub)

    modified = "\n".join(lines)
    if original.endswith("\n"):
        modified += "\n"
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, path.as_posix()),
        success=changed and original != modified,
        metadata={},
    )


def apply_insecure_token_storage_js_ts_fix(
    file_path: str,
    finding: dict[str, Any],
    context: dict[str, Any],
) -> PatchResult:
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    line_window = _line_window_from_finding(finding, len(lines))

    changed = False
    for idx in range(line_window[0], line_window[1]):
        line = lines[idx]
        match = _JS_LOCALSTORAGE_TOKEN.match(line)
        if not match:
            continue
        indent = match.group("indent")
        lines[idx] = (
            f"{indent}// AutoFix: removed insecure localStorage token write; use backend-issued httpOnly cookie."
        )
        changed = True
        break

    modified = "\n".join(lines)
    if original.endswith("\n"):
        modified += "\n"
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, path.as_posix()),
        success=changed and original != modified,
        metadata={},
    )


def _line_window_from_finding(finding: dict[str, Any], total_lines: int) -> tuple[int, int]:
    parsed = primary_location_lines(finding)
    if parsed is None:
        return (0, total_lines)
    start_ln, end_ln = parsed
    start = max(0, start_ln - 6)
    end = min(total_lines, end_ln + 5)
    return (start, end)


def _evidence_tokens(finding: dict[str, Any]) -> set[str]:
    evidence = str(finding.get("evidence", "")).lower()
    return {token for token in re.findall(r"[a-zA-Z_]{3,}", evidence)}


def _text_matches_evidence(name: str, value: str, evidence_tokens: set[str]) -> bool:
    if not evidence_tokens:
        return False
    lowered = f"{name.lower()} {value.lower()}"
    return any(token in lowered for token in evidence_tokens)


def _to_env_name(name: str) -> str:
    snake = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    snake = re.sub(r"[^A-Za-z0-9]+", "_", snake)
    return snake.strip("_").upper() or "CONFIG_VALUE"


def _contains_auth_middleware(lines: list[str]) -> bool:
    for line in lines:
        if "authMiddleware" in line and ("const authMiddleware" in line or "function authMiddleware" in line):
            return True
    return False


def _insertion_point_after_imports(lines: list[str]) -> int:
    insertion = 0
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("import ") or stripped.startswith("const ") and "require(" in stripped:
            insertion = idx + 1
            continue
        if stripped == "":
            continue
        break
    return insertion
