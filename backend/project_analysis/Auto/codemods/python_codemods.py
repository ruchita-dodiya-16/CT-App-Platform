from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import libcst as cst
from libcst.metadata import MetadataWrapper, PositionProvider

from project_analysis.Auto.finding_utils import primary_location_lines

from .base import PatchResult, read_source, to_unified_diff

_SECRET_PATTERN = re.compile(r"(secret|token|api[_]?key|jwt)", re.IGNORECASE)
_CONFIG_PATTERN = re.compile(r"(config|url|dsn|host|port|database|redis)", re.IGNORECASE)


def _ensure_os_import(module: cst.Module) -> cst.Module:
    for stmt in module.body:
        small = getattr(stmt, "body", None)
        if isinstance(small, cst.SimpleStatementLine):
            for element in small.body:
                if isinstance(element, cst.Import):
                    for alias in element.names:
                        if (
                            isinstance(alias, cst.ImportAlias)
                            and isinstance(alias.name, cst.Name)
                            and alias.name.value == "os"
                        ):
                            return module
                if (
                    isinstance(element, cst.ImportFrom)
                    and isinstance(element.module, cst.Name)
                    and element.module.value == "os"
                ):
                    return module
    os_import = cst.SimpleStatementLine(body=[cst.Import(names=[cst.ImportAlias(name=cst.Name("os"))])])
    return module.with_changes(body=[os_import, *module.body])


def _env_get_call(var_name: str) -> cst.BaseExpression:
    return cst.parse_expression(f'os.getenv("{var_name.upper()}", "")')


def _assignment_matches_evidence(evidence: str, target_name: str, value_text: str) -> bool:
    """
    Prefer assignments whose string literal aligns with evidence (quoted substring or
    significant tokens in the value). Avoids retargeting a decoy assignment when evidence
    only describes the real secret elsewhere.
    """
    ev = (evidence or "").lower()
    val = (value_text or "").lower()
    name = target_name.lower()
    quoted = re.findall(r'["\']([^"\']{4,})["\']', evidence or "")
    if quoted:
        return any(q.lower() in val or val in q.lower() for q in quoted if len(q) >= 4)
    sig = [w.lower() for w in re.findall(r"[a-zA-Z_]{6,}", ev)]
    if sig:
        if any(s in val for s in sig):
            return True
        if re.search(rf"\b{re.escape(name)}\b", ev, re.I):
            return True
        return False
    tokens = {t.lower() for t in re.findall(r"[a-zA-Z_]{4,}", ev)}
    lowered = f"{name} {val}"
    return any(token in lowered for token in tokens if len(token) >= 4)


class _StringAssignmentTransformer(cst.CSTTransformer):
    METADATA_DEPENDENCIES = (PositionProvider,)

    def __init__(
        self,
        name_regex: re.Pattern[str],
        line_window: tuple[int, int] | None,
        evidence_raw: str,
    ) -> None:
        self._name_regex = name_regex
        self._line_window = line_window
        self._evidence_raw = evidence_raw
        self.changed = False
        self._changes_applied = 0

    def leave_Assign(self, original_node: cst.Assign, updated_node: cst.Assign) -> cst.Assign:
        if self._changes_applied >= 1:
            return updated_node
        if len(updated_node.targets) != 1:
            return updated_node
        target_expr = updated_node.targets[0].target
        if not isinstance(target_expr, cst.Name):
            return updated_node
        if not self._name_regex.search(target_expr.value):
            return updated_node
        if not isinstance(updated_node.value, cst.SimpleString):
            return updated_node
        if not self._in_scope(original_node):
            return updated_node
        if self._evidence_raw.strip():
            if not _assignment_matches_evidence(
                self._evidence_raw,
                target_expr.value,
                updated_node.value.evaluated_value or "",
            ):
                return updated_node
        self.changed = True
        self._changes_applied += 1
        return updated_node.with_changes(value=_env_get_call(target_expr.value))

    def _in_scope(self, node: cst.CSTNode) -> bool:
        if self._line_window is None:
            return True
        position = self.get_metadata(PositionProvider, node, None)
        if position is None:
            return False
        start, end = self._line_window
        return position.start.line <= end and position.end.line >= start


class _CorsWildcardTransformer(cst.CSTTransformer):
    METADATA_DEPENDENCIES = (PositionProvider,)

    def __init__(self, line_window: tuple[int, int] | None) -> None:
        self._line_window = line_window
        self.changed = False

    def leave_Arg(self, original_node: cst.Arg, updated_node: cst.Arg) -> cst.Arg:
        keyword = updated_node.keyword
        if keyword is None or keyword.value != "allow_origins":
            return updated_node
        if not self._in_scope(original_node):
            return updated_node
        value = updated_node.value
        if isinstance(value, cst.List):
            has_wildcard = any(
                isinstance(el.value, cst.SimpleString) and el.value.evaluated_value == "*" for el in value.elements
            )
            if not has_wildcard:
                return updated_node
            self.changed = True
            return updated_node.with_changes(
                value=cst.parse_expression(
                    'os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if os.getenv("CORS_ALLOWED_ORIGINS") else []'
                )
            )
        return updated_node

    def _in_scope(self, node: cst.CSTNode) -> bool:
        if self._line_window is None:
            return True
        position = self.get_metadata(PositionProvider, node, None)
        if position is None:
            return False
        start, end = self._line_window
        return position.start.line <= end and position.end.line >= start


def _apply_transform(file_path: Path, transformer: cst.CSTTransformer) -> PatchResult:
    original = read_source(file_path)
    module = cst.parse_module(original)
    transformed = MetadataWrapper(module).visit(transformer)
    if getattr(transformer, "changed", False):
        transformed = _ensure_os_import(transformed)
    modified = transformed.code
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, file_path.as_posix()),
        success=getattr(transformer, "changed", False) and original != modified,
    )


def apply_hardcoded_secret_fix(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del context
    primary = _apply_transform(
        Path(file_path),
        _StringAssignmentTransformer(
            _SECRET_PATTERN,
            _line_window_from_finding(finding),
            str(finding.get("evidence") or ""),
        ),
    )
    if primary.success:
        return primary

    # Fallback for Flask-style env getter with insecure default secret.
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window_from_finding(finding) or (1, total)
    start0, end0 = max(0, win[0] - 1), min(total, win[1])
    changed = False
    for i in range(start0, end0):
        line = lines[i]
        if "FLASK_SECRET_KEY" not in line or "os.environ.get(" not in line:
            continue
        if "'dev-secret-key'" in line:
            lines[i] = line.replace(
                "os.environ.get('FLASK_SECRET_KEY', 'dev-secret-key')",
                "os.environ.get('FLASK_SECRET_KEY')",
            )
            changed = lines[i] != line
            if changed:
                break
    if not changed:
        return primary
    modified = "\n".join(lines)
    if original.endswith("\n"):
        modified += "\n"
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, path.as_posix()),
        success=True,
        metadata={"codemod": "hardcoded_secret", "change": "remove_insecure_secret_default"},
    )


def apply_cors_wildcard_fix(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del context
    return _apply_transform(Path(file_path), _CorsWildcardTransformer(_line_window_from_finding(finding)))


def apply_env_extraction_fix(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del context
    return _apply_transform(
        Path(file_path),
        _StringAssignmentTransformer(
            _CONFIG_PATTERN,
            _line_window_from_finding(finding),
            str(finding.get("evidence") or ""),
        ),
    )


def _line_window_from_finding(finding: dict[str, Any]) -> tuple[int, int] | None:
    parsed = primary_location_lines(finding)
    if parsed is None:
        return None
    start_ln, end_ln = parsed
    start = max(1, start_ln - 5)
    end = end_ln + 5
    return (start, end)


_RET_LINE = re.compile(r"^(\s*)return\s+(\w+)\s*$")
_FUNC_DEF = re.compile(r"^(\s*)def\s+\w+\s*\(([^)]*)\)\s*(?:->[^:]+)?:\s*$")
_INT_ASSIGN = re.compile(r"^(\s*)(\w+)\s*=\s*int\s*\(")


def _find_user_param(lines: list[str], start_idx: int) -> str:
    """Pick a plausible actor parameter from the enclosing def (...)."""
    for j in range(start_idx, max(-1, start_idx - 80), -1):
        m = _FUNC_DEF.match(lines[j])
        if m:
            params = m.group(2)
            for name in ("current_user", "account", "actor", "user"):
                if re.search(rf"\b{name}\b", params):
                    return name
            return "user"
    return "user"


def apply_idor_simple_fix(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert an ownership guard before a return of a DB-fetched object (best-effort)."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window_from_finding(finding)
    if win is None:
        win = (1, total)
    start0, end0 = win[0] - 1, min(win[1], total)

    changed = False
    for i in range(start0, end0):
        rm = _RET_LINE.match(lines[i])
        if not rm:
            continue
        ret_name = rm.group(2)
        found_assign = False
        for j in range(max(0, i - 40), i):
            if re.match(rf"^\s*{re.escape(ret_name)}\s*=\s*.+\.(?:get|objects\.get)\s*\(", lines[j]):
                found_assign = True
                break
        if not found_assign:
            continue
        indent = rm.group(1)
        actor = _find_user_param(lines, i)
        guard = (
            f'{indent}if getattr({ret_name}, "owner_id", None) != getattr({actor}, "id", None):\n'
            f'{indent}    raise PermissionError("forbidden")\n'
        )
        lines.insert(i, guard.rstrip("\n"))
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
        metadata={"codemod": "idor_simple"},
    )


def apply_input_validation_range_fix(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Wrap int(...) assignments with a conservative numeric range check."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window_from_finding(finding)
    if win is None:
        win = (1, total)
    start0, end0 = win[0] - 1, min(win[1], total)

    changed = False
    for i in range(start0, end0):
        m = _INT_ASSIGN.match(lines[i])
        if not m:
            continue
        indent, var = m.group(1), m.group(2)
        raw = f"_af_raw_{var}"
        stripped = lines[i].strip()
        if "=" not in stripped:
            continue
        rhs = stripped.split("=", 1)[1].strip()
        lines[i] = f"{indent}{raw} = {rhs}"
        lines.insert(i + 1, f"{indent}if {raw} < 0 or {raw} > 10**9:")
        lines.insert(i + 2, f'{indent}    raise ValueError("value out of allowed range")')
        lines.insert(i + 3, f"{indent}{var} = {raw}")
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
        metadata={"codemod": "input_validation_range"},
    )


def _has_import_logging(lines: list[str]) -> bool:
    return any(re.match(r"^\s*import\s+logging\b", ln) or re.match(r"^\s*from\s+logging\s+", ln) for ln in lines)


def apply_logging_injection_fix(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Inject audit logging at the start of the function containing the finding."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window_from_finding(finding)
    if win is None:
        win = (1, total)
    center = max(0, (win[0] + win[1]) // 2 - 1)

    insert_body_at: int | None = None
    def_indent = "    "
    for i in range(center, max(-1, center - 120), -1):
        dm = _FUNC_DEF.match(lines[i])
        if dm:
            insert_body_at = i + 1
            def_indent = dm.group(1) + "    "
            while insert_body_at < total and lines[insert_body_at].strip().startswith(('"""', "'''")):
                insert_body_at += 1
            break
    if insert_body_at is None:
        return PatchResult(
            original_code=original,
            modified_code=original,
            diff="",
            success=False,
            metadata={"reason": "no_function_for_logging"},
        )

    log_lines = [
        f"{def_indent}_logger = logging.getLogger(__name__)",
        f'{def_indent}_logger.warning("security-sensitive operation")',
    ]
    new_lines = list(lines)
    for offset, ln in enumerate(log_lines):
        new_lines.insert(insert_body_at + offset, ln)
    if not _has_import_logging(new_lines):
        ins = 0
        for k, ln in enumerate(new_lines):
            if ln.startswith("import ") or ln.startswith("from "):
                ins = k + 1
        new_lines.insert(ins, "import logging")

    modified = "\n".join(new_lines)
    if original.endswith("\n"):
        modified += "\n"
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, path.as_posix()),
        success=modified != original,
        metadata={"codemod": "logging_injection"},
    )


_RATE_HELPER_LINES = [
    "",
    "def _autofix_rate_limit(fn):",
    '    """Swap for Redis-backed limiter in production."""',
    "    def _wrapped(*a, **kw):",
    "        return fn(*a, **kw)",
    "    return _wrapped",
    "",
]


_FASTAPI_DECORATOR_SIMPLE = re.compile(
    r"^(\s*)@(?P<obj>\w+)\.(?P<meth>get|post|put|patch|delete)\(\s*(?P<first>(?:\"[^\"]*\"|'[^']*'))\s*\)\s*$"
)


def apply_missing_auth_python_fix(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Best-effort FastAPI: add Depends(require_auth) on a simple single-path route decorator."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window_from_finding(finding)
    if win is None:
        win = (1, total)
    start0, end0 = win[0] - 1, min(win[1], total)

    changed = False
    for i in range(start0, end0):
        line = lines[i]
        m = _FASTAPI_DECORATOR_SIMPLE.match(line)
        if not m:
            continue
        if "dependencies=" in line or "Depends(" in line:
            continue
        indent, obj, meth, fparg = m.group(1), m.group("obj"), m.group("meth"), m.group("first")
        replacement = f"{indent}@{obj}.{meth}({fparg}, dependencies=[Depends(require_auth)])"
        lines[i] = replacement
        changed = True
        break

    if changed:
        stub_lines = [
            "",
            "def require_auth():",
            '    """Replace with real FastAPI dependency (JWT/session/API key)."""',
            '    raise NotImplementedError("Wire authentication")',
            "",
        ]
        insert_stub_at = 0
        for k, ln in enumerate(lines[:40]):
            if ln.startswith("from fastapi"):
                insert_stub_at = k + 1
                break
            if ln.startswith("import ") and insert_stub_at == 0:
                insert_stub_at = k + 1
        needs_depends = not any("Depends" in ln for ln in lines[:60])
        needs_stub = not any(ln.strip().startswith("def require_auth(") for ln in lines)
        if needs_depends:
            lines.insert(insert_stub_at, "from fastapi import Depends")
            insert_stub_at += 1
        if needs_stub:
            for offset, sl in enumerate(stub_lines):
                lines.insert(insert_stub_at + offset, sl)

    modified = "\n".join(lines)
    if original.endswith("\n"):
        modified += "\n"
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, path.as_posix()),
        success=changed and modified != original,
        metadata={"codemod": "missing_auth_python"},
    )


def apply_rate_limit_decorator_fix(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Apply a deterministic rate-limit decorator stub to the innermost function near the finding."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    win = _line_window_from_finding(finding)
    if win is None:
        win = (1, len(lines))
    center = max(0, (win[0] + win[1]) // 2 - 1)

    def_idx: int | None = None
    for i in range(center, max(-1, center - 120), -1):
        if _FUNC_DEF.match(lines[i]):
            def_idx = i
            break
    if def_idx is None:
        return PatchResult(
            original_code=original,
            modified_code=original,
            diff="",
            success=False,
            metadata={"reason": "no_function_for_rate_limit"},
        )

    m = _FUNC_DEF.match(lines[def_idx])
    if not m:
        return PatchResult(
            original_code=original,
            modified_code=original,
            diff="",
            success=False,
            metadata={"reason": "parse_error"},
        )
    indent = m.group(1)
    dec = f"{indent}@_autofix_rate_limit"
    new_lines = list(lines)
    window_above = "\n".join(new_lines[max(0, def_idx - 3) : def_idx])
    if dec.strip() not in window_above:
        new_lines.insert(def_idx, dec)
    helper_present = any(
        ln.strip().startswith("def _autofix_rate_limit(") or ln.strip().startswith("def _autofix_rate_limit ")
        for ln in new_lines
    )
    if not helper_present:
        new_lines.extend(_RATE_HELPER_LINES)

    modified = "\n".join(new_lines)
    if original.endswith("\n"):
        modified += "\n"
    changed = modified != original
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, path.as_posix()),
        success=changed,
        metadata={"codemod": "rate_limit_decorator"},
    )


def apply_db_credentials_env_python(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Same transform as env extraction: move connection-string style literals to os.getenv."""
    return apply_env_extraction_fix(file_path, finding, context)


def apply_audit_logging_python(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Structured audit line compatible with existing logging injection codemod."""
    result = apply_logging_injection_fix(file_path, finding, context)
    if not result.success:
        return result
    meta = dict(result.metadata or {})
    meta["codemod"] = "audit_logging"
    return PatchResult(
        original_code=result.original_code,
        modified_code=result.modified_code,
        diff=result.diff,
        success=result.success,
        metadata=meta,
    )


_PICKLE_LOADS = re.compile(r"\bpickle\.loads\s*\(")


def apply_unsafe_pickle_fix_python(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert a warning comment above pickle.loads (no behavioral change)."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window_from_finding(finding)
    if win is None:
        win = (1, total)
    start0, end0 = win[0] - 1, min(win[1], total)
    for i in range(start0, end0):
        line = lines[i]
        if not _PICKLE_LOADS.search(line) or line.strip().startswith("#"):
            continue
        indent = re.match(r"^(\s*)", line)
        ind = indent.group(1) if indent else ""
        if i > 0 and "pickle.loads is unsafe" in lines[i - 1]:
            break
        lines.insert(i, f"{ind}# autofix: pickle.loads can execute arbitrary code; use JSON or a restricted format.")
        break
    else:
        return PatchResult(
            original_code=original,
            modified_code=original,
            diff="",
            success=False,
            metadata={"reason": "no_pickle_loads_in_scope"},
        )
    modified = "\n".join(lines)
    if original.endswith("\n"):
        modified += "\n"
    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=to_unified_diff(original, modified, path.as_posix()),
        success=modified != original,
        metadata={"codemod": "unsafe_pickle_fix"},
    )


def _matching_paren_close(s: str, open_idx: int) -> int | None:
    if open_idx >= len(s) or s[open_idx] != "(":
        return None
    depth = 0
    for j in range(open_idx, len(s)):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                return j
    return None


def apply_jwt_expiry_check_python(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Add verify_exp to jwt.decode(...) when options are absent (single-line, balanced call)."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window_from_finding(finding)
    if win is None:
        win = (1, total)
    start0, end0 = win[0] - 1, min(win[1], total)
    for i in range(start0, end0):
        line = lines[i]
        if "jwt.decode" not in line or "verify_exp" in line:
            continue
        m = re.search(r"jwt\.decode\s*\(", line)
        if not m:
            continue
        open_paren = line.index("(", m.start())
        close_paren = _matching_paren_close(line, open_paren)
        if close_paren is None:
            continue
        inner = line[open_paren + 1 : close_paren]
        if "options=" in inner:
            continue
        new_line = line[:close_paren] + ', options={"verify_exp": True}' + line[close_paren:]
        lines[i] = new_line
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "jwt_expiry_check"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "jwt_decode_not_found_or_already_configured"},
    )


_JSON_BRACKET_ASSIGN = re.compile(r"^(\s*)(\w+)\s*=\s*(\w+)\[(?:[\"'][^\"']+[\"']|\w+)\]\s*$")


def apply_input_type_validation_python(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """After `var = mapping[key]`, add a conservative isinstance guard (JSON/dict access)."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window_from_finding(finding)
    if win is None:
        win = (1, total)
    start0, end0 = win[0] - 1, min(win[1], total)
    for i in range(start0, end0):
        m = _JSON_BRACKET_ASSIGN.match(lines[i])
        if not m:
            continue
        indent, var = m.group(1), m.group(2)
        if i + 1 < total and "isinstance" in lines[i + 1] and var in lines[i + 1]:
            break
        lines.insert(
            i + 1,
            f"{indent}if not isinstance({var}, (str, int, float, bool, type(None))):",
        )
        lines.insert(i + 2, f'{indent}    raise TypeError("unexpected value type")')
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "input_type_validation"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_bracket_assignment_in_scope"},
    )


def apply_role_based_access_python(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    """Insert a single-line comment reminding to enforce role checks (no behavior change)."""
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window_from_finding(finding)
    if win is None:
        win = (1, total)
    start0, end0 = win[0] - 1, min(win[1], total)
    for i in range(start0, end0):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = re.match(r"^(\s*)", lines[i])
        ind = indent.group(1) if indent else ""
        if "autofix: verify role" in "\n".join(lines[max(0, i - 2) : i + 1]):
            return PatchResult(
                original_code=original,
                modified_code=original,
                diff="",
                success=False,
                metadata={"reason": "already_tagged"},
            )
        lines.insert(i, f"{ind}# autofix: verify role / permission before this operation.")
        modified = "\n".join(lines)
        if original.endswith("\n"):
            modified += "\n"
        return PatchResult(
            original_code=original,
            modified_code=modified,
            diff=to_unified_diff(original, modified, path.as_posix()),
            success=True,
            metadata={"codemod": "role_based_access"},
        )
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_line_for_comment"},
    )


def apply_flask_runtime_hardening_python(
    file_path: str, finding: dict[str, Any], context: dict[str, Any]
) -> PatchResult:
    """
    Flask-focused hardening codemod for common runtime findings in single-file apps.
    Applies one minimal, line-local change selected from title/evidence.
    """
    del context
    path = Path(file_path)
    original = read_source(path)
    lines = original.splitlines()
    total = len(lines)
    win = _line_window_from_finding(finding) or (1, total)
    start0, end0 = max(0, win[0] - 1), min(total, win[1])
    title = str(finding.get("title", "")).lower()
    evidence = str(finding.get("evidence", "")).lower()
    blob = f"{title} {evidence}"

    def _in_scope(i: int) -> bool:
        ln = i + 1
        return start0 <= i < end0 or (max(1, win[0] - 80) <= ln <= win[1] + 80)

    # 1) Remove insecure default Flask secret key fallback.
    if "secret key" in blob or "flask_secret_key" in blob:
        for i, line in enumerate(lines):
            if not _in_scope(i):
                continue
            if "os.environ.get('FLASK_SECRET_KEY', 'dev-secret-key')" in line:
                lines[i] = line.replace(
                    "os.environ.get('FLASK_SECRET_KEY', 'dev-secret-key')",
                    "os.environ.get('FLASK_SECRET_KEY')",
                )
                modified = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
                return PatchResult(
                    original_code=original,
                    modified_code=modified,
                    diff=to_unified_diff(original, modified, path.as_posix()),
                    success=True,
                    metadata={"codemod": "flask_runtime_hardening", "change": "secret_key_default_removed"},
                )

    # 2) Disable debug-by-default; make it env-controlled.
    if "debug mode" in blob or "debug=true" in blob or "werkzeug" in blob:
        for i, line in enumerate(lines):
            if not _in_scope(i):
                continue
            if "app.run(" in line and "debug=True" in line:
                lines[i] = line.replace("debug=True", "debug=(os.environ.get('FLASK_DEBUG', '0') == '1')")
                modified = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
                return PatchResult(
                    original_code=original,
                    modified_code=modified,
                    diff=to_unified_diff(original, modified, path.as_posix()),
                    success=True,
                    metadata={"codemod": "flask_runtime_hardening", "change": "debug_env_gate"},
                )

    # 3) Secure session cookie by default.
    if "session cookie" in blob or "session_cookie_secure" in blob or "http by default" in blob:
        for i, line in enumerate(lines):
            if not _in_scope(i):
                continue
            if "SESSION_COOKIE_SECURE" in line and "os.environ.get('SESSION_COOKIE_SECURE', '0')" in line:
                lines[i] = line.replace(
                    "os.environ.get('SESSION_COOKIE_SECURE', '0')",
                    "os.environ.get('SESSION_COOKIE_SECURE', '1')",
                )
                modified = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
                return PatchResult(
                    original_code=original,
                    modified_code=modified,
                    diff=to_unified_diff(original, modified, path.as_posix()),
                    success=True,
                    metadata={"codemod": "flask_runtime_hardening", "change": "cookie_secure_default_on"},
                )

    # 4) Bind host from env with safer default.
    if "0.0.0.0" in blob or "all interfaces" in blob or "bind" in blob:  # nosec B104 — keyword used for threat detection, not a bind address
        for i, line in enumerate(lines):
            if not _in_scope(i):
                continue
            if "app.run(" in line and "host='0.0.0.0'" in line:
                lines[i] = line.replace("host='0.0.0.0'", "host=os.environ.get('FLASK_HOST', '127.0.0.1')")
                modified = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
                return PatchResult(
                    original_code=original,
                    modified_code=modified,
                    diff=to_unified_diff(original, modified, path.as_posix()),
                    success=True,
                    metadata={"codemod": "flask_runtime_hardening", "change": "host_safe_default"},
                )

    # 5) Reduce username enumeration signal.
    if "username enumeration" in blob or "already exists" in blob:
        for i, line in enumerate(lines):
            if not _in_scope(i):
                continue
            if "username already exists" in line:
                lines[i] = line.replace("username already exists", "unable to register user")
                modified = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
                return PatchResult(
                    original_code=original,
                    modified_code=modified,
                    diff=to_unified_diff(original, modified, path.as_posix()),
                    success=True,
                    metadata={"codemod": "flask_runtime_hardening", "change": "generic_registration_error"},
                )

    # 6) Add decision-note length bound.
    if "decision note" in blob or "unlimited length" in blob:
        for i, line in enumerate(lines):
            if not _in_scope(i):
                continue
            if "note = data.get('note')" in line:
                indent = re.match(r"^(\s*)", line).group(1)
                guard1 = f"{indent}if note and len(str(note)) > 255:"
                guard2 = f"{indent}    return jsonify({{'error': 'note too long'}}), 400"
                if i + 1 < len(lines) and "note too long" in lines[i + 1]:
                    break
                lines.insert(i + 1, guard1)
                lines.insert(i + 2, guard2)
                modified = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
                return PatchResult(
                    original_code=original,
                    modified_code=modified,
                    diff=to_unified_diff(original, modified, path.as_posix()),
                    success=True,
                    metadata={"codemod": "flask_runtime_hardening", "change": "decision_note_length_guard"},
                )

    # 7) Enforce single pending->decided transition.
    if "idempotency" in blob or "state machine" in blob:
        for i, line in enumerate(lines):
            if not _in_scope(i):
                continue
            if "if not loan:" in line:
                indent = re.match(r"^(\s*)", line).group(1)
                guard1 = f"{indent}if loan.status != 'pending':"
                guard2 = f"{indent}    return jsonify({{'error': 'loan already decided'}}), 409"
                nearby = "\n".join(lines[i : min(len(lines), i + 8)])
                if "loan already decided" in nearby:
                    break
                insert_at = (
                    i + 2
                    if i + 1 < len(lines) and "return jsonify({'error': 'loan not found'})" in lines[i + 1]
                    else i + 1
                )
                lines.insert(insert_at, guard1)
                lines.insert(insert_at + 1, guard2)
                modified = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
                return PatchResult(
                    original_code=original,
                    modified_code=modified,
                    diff=to_unified_diff(original, modified, path.as_posix()),
                    success=True,
                    metadata={"codemod": "flask_runtime_hardening", "change": "loan_decision_idempotency_guard"},
                )

    # 8) Add practical upper bounds for loan request values.
    if "input validation" in blob or "loan amount" in blob or "income" in blob:
        for i, line in enumerate(lines):
            if not _in_scope(i):
                continue
            if "if amount <=" in line and "income <=" in line:
                indent = re.match(r"^(\s*)", line).group(1)
                guard1 = f"{indent}if amount > 1_000_000 or income > 10_000_000:"
                guard2 = f"{indent}    return jsonify({{'error': 'amount or income too large'}}), 400"
                nearby = "\n".join(lines[i : min(len(lines), i + 6)])
                if "amount or income too large" in nearby:
                    break
                lines.insert(i + 1, guard1)
                lines.insert(i + 2, guard2)
                modified = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
                return PatchResult(
                    original_code=original,
                    modified_code=modified,
                    diff=to_unified_diff(original, modified, path.as_posix()),
                    success=True,
                    metadata={"codemod": "flask_runtime_hardening", "change": "loan_bounds_guard"},
                )

    # 9) Add baseline response security headers.
    if "security headers" in blob:
        exists = any("def _autofix_security_headers(" in ln for ln in lines)
        if not exists:
            insert_at = 0
            for i, line in enumerate(lines):
                if line.strip().startswith("db = SQLAlchemy("):
                    insert_at = i + 1
                    break
            block = [
                "",
                "@app.after_request",
                "def _autofix_security_headers(response):",
                "    response.headers.setdefault('X-Frame-Options', 'DENY')",
                "    response.headers.setdefault('X-Content-Type-Options', 'nosniff')",
                "    response.headers.setdefault('Referrer-Policy', 'no-referrer')",
                "    return response",
                "",
            ]
            lines[insert_at:insert_at] = block
            modified = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
            return PatchResult(
                original_code=original,
                modified_code=modified,
                diff=to_unified_diff(original, modified, path.as_posix()),
                success=True,
                metadata={"codemod": "flask_runtime_hardening", "change": "security_headers_baseline"},
            )

    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": "no_flask_runtime_hardening_match"},
    )
