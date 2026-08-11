"""Syntax validation for AutoFix patch candidates.

Returns a tri-state status string: "pass", "fail", or "tool_unavailable".

Language rules
--------------
- Python        : built-in ``compile()``, always deterministic.
- JavaScript    : ``node --check`` when node is on PATH; tool_unavailable otherwise.
- TypeScript    : tsc ``--noEmit`` via the repo's package manager (pnpm/npm/yarn/npx).
                  NEVER uses ``node --check`` — node's syntax checker does not understand
                  TypeScript syntax and rejects valid .ts/.tsx files.
                  Falls back to tree-sitter parse if tsc is unavailable.
                  Reports "tool_unavailable" (not "fail") when neither tsc nor tree-sitter
                  is available, so callers can downgrade to Tier 2 instead of Tier 3.
- Everything else: non-empty content check.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

# TypeScript-specific error code prefixes that indicate real parse/syntax errors
# (TS1xxx range).  Type errors (TS2xxx) and semantic issues (TS4xxx/TS5xxx) must
# not cause a "fail" when running in isolation mode.
_TS_SYNTAX_ERROR_CODES = frozenset(
    [
        "TS1005",  # ',' expected
        "TS1003",  # identifier expected
        "TS1002",  # unterminated string literal
        "TS1009",  # trailing comma not allowed
        "TS1128",  # declaration or statement expected
        "TS1109",  # expression expected
        "TS1161",  # unterminated template literal
        "TS1155",  # 'const' declarations must be initialized
    ]
)


def run_syntax_validation(language: str, modified_code: str, workspace_root: str = "") -> str:
    """Validate patch candidate syntax.

    Returns one of:
      "pass"             — syntax is valid
      "fail"             — syntax is definitely invalid
      "tool_unavailable" — tooling not installed; treat as soft fail (Tier 2 cap)
    """
    if language == "python":
        try:
            compile(modified_code, "<autofix>", "exec")
            return "pass"
        except SyntaxError:
            return "fail"

    if language == "typescript":
        return _run_typescript_check(modified_code, extension=".ts", workspace_root=workspace_root)

    if language == "tsx":
        return _run_typescript_check(modified_code, extension=".tsx", workspace_root=workspace_root)

    if language == "javascript":
        return _run_node_syntax_check(modified_code, extension=".js")

    # For unknown languages a non-empty check is sufficient.
    return "pass" if modified_code.strip() else "fail"


# ---------------------------------------------------------------------------
# TypeScript validation
# ---------------------------------------------------------------------------


def _run_typescript_check(code: str, extension: str = ".ts", workspace_root: str = "") -> str:
    """Validate TypeScript/TSX syntax using the project's tsc installation.

    Strategy:
    1. Write code to a temp file with the correct extension.
    2. Find nearest tsconfig.json from workspace_root.
    3. Try tsc via pnpm/npm/yarn/npx in order.
    4. Parse output: only TS1xxx codes (parse errors) count as "fail".
    5. If no tsc found, try tree-sitter as fallback.
    6. If neither available → "tool_unavailable".
    """
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        ts_file = tmp_path / f"autofix_candidate{extension}"
        ts_file.write_text(code, encoding="utf-8")

        # Try to find nearest tsconfig.json for project-aware check.
        tsconfig = _find_tsconfig(workspace_root) if workspace_root else None

        tsc_result = _try_tsc(ts_file, tsconfig, workspace_root=workspace_root)
        if tsc_result is not None:
            return tsc_result

    # Fallback: tree-sitter parse (no subprocess needed).
    tree_sitter_result = _try_tree_sitter_ts(code)
    if tree_sitter_result is not None:
        return tree_sitter_result

    logger.debug("TypeScript syntax validation: no tsc or tree-sitter available → tool_unavailable")
    return "tool_unavailable"


def _find_tsconfig(workspace_root: str) -> Path | None:
    """Walk up from workspace_root to find the nearest tsconfig.json."""
    try:
        candidate = Path(workspace_root).resolve()
        for _ in range(8):  # limit depth
            tsconfig = candidate / "tsconfig.json"
            if tsconfig.is_file():
                return tsconfig
            parent = candidate.parent
            if parent == candidate:
                break
            candidate = parent
    except Exception:
        pass
    return None


def _try_tsc(ts_file: Path, tsconfig: Path | None, workspace_root: str = "") -> str | None:
    """Attempt TypeScript syntax check via tsc. Returns "pass"/"fail" or None if unavailable."""
    # Build base args — check only the one temp file in isolation.
    base_args = ["--noEmit", "--pretty", "false", "--allowJs", "false"]
    if tsconfig:
        base_args += ["--project", str(tsconfig)]
    else:
        # Minimal standalone options when no tsconfig exists.
        base_args += [
            "--target",
            "ES2020",
            "--module",
            "commonjs",
            "--strict",
            "false",
            "--skipLibCheck",
            "true",
            "--isolatedModules",
            "true",
        ]
    base_args.append(str(ts_file))

    cwd = workspace_root if workspace_root and Path(workspace_root).is_dir() else None

    # Package manager candidates, in preference order.
    candidates: list[list[str]] = [
        ["pnpm", "exec", "tsc", "--", *base_args],
        ["npm", "exec", "--", "tsc", *base_args],
        ["yarn", "tsc", *base_args],
        ["npx", "--no-install", "tsc", *base_args],
    ]

    for cmd in candidates:
        binary = cmd[0]
        if not shutil.which(binary):
            continue
        try:
            completed = subprocess.run(
                cmd,
                check=False,
                capture_output=True,
                text=True,
                cwd=cwd,
                timeout=30,
            )
            if completed.returncode == 0:
                return "pass"
            # Only treat TS1xxx codes (parse/syntax errors) as real failures.
            output = (completed.stdout or "") + (completed.stderr or "")
            if _has_ts_syntax_errors(output):
                logger.debug("tsc reported syntax errors for candidate:\n%s", output[:500])
                return "fail"
            # Type errors / project mismatches on unrelated files → not a syntax fail.
            logger.debug(
                "tsc returned non-zero but no TS1xxx syntax errors; treating as pass. output[:300]=%s",
                output[:300],
            )
            return "pass"
        except subprocess.TimeoutExpired:
            logger.debug("tsc timed out for %s via %s", ts_file.name, binary)
            continue
        except Exception as exc:
            logger.debug("tsc invocation failed via %s: %s", binary, exc)
            continue

    return None  # No tsc found


def _has_ts_syntax_errors(tsc_output: str) -> bool:
    """Return True if tsc output contains TS1xxx parse/syntax error codes."""
    for line in tsc_output.splitlines():
        for code in _TS_SYNTAX_ERROR_CODES:
            if code in line:
                return True
    # Also catch generic "error TS1" prefix.
    return "error TS1" in tsc_output


def _try_tree_sitter_ts(code: str) -> str | None:
    """Use tree-sitter as a fallback TypeScript syntax checker. Returns "pass"/"fail" or None."""
    try:
        from tree_sitter import Language, Parser  # type: ignore[import]
        import tree_sitter_typescript  # type: ignore[import]

        lang = Language(tree_sitter_typescript.language_typescript())
        parser = Parser()
        parser.set_language(lang)
        tree = parser.parse(code.encode())
        # tree-sitter marks syntax errors with ERROR or MISSING nodes.
        if tree.root_node.has_error:
            return "fail"
        return "pass"
    except Exception:
        return None


# ---------------------------------------------------------------------------
# JavaScript validation
# ---------------------------------------------------------------------------


def _run_node_syntax_check(code: str, extension: str = ".js") -> str:
    """Validate JavaScript syntax with ``node --check``.

    Returns "pass", "fail", or "tool_unavailable".
    """
    node = shutil.which("node")
    if not node:
        return "tool_unavailable"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"autofix_candidate{extension}"
        path.write_text(code, encoding="utf-8")
        try:
            completed = subprocess.run(
                [node, "--check", str(path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
            return "pass" if completed.returncode == 0 else "fail"
        except subprocess.TimeoutExpired:
            return "tool_unavailable"
        except Exception:
            return "tool_unavailable"
