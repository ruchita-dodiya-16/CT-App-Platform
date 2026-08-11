"""AST-aware hardcoded secret codemod for JS/TS.

Detects string literals assigned to sensitive identifiers and replaces them
with process.env lookups. Uses tree-sitter for accurate AST traversal.

Node types targeted:
  - variable_declarator (const/let/var)  -> value is string or plain template
  - pair (object property)               -> value is string
  - public_field_definition (class body) -> value is string
  - assignment_expression                -> right side is string

Explicitly skipped:
  - nodes inside import/export declarations
  - nodes inside comments
  - strings that look like route paths (/api/...), user messages, empty strings
  - already-env-based values (process.env.*)
  - template literals with interpolations
"""

from __future__ import annotations

import re
from typing import Any

from project_analysis.Auto.finding_utils import primary_location_lines

from .edits import SourceEdit, apply_edits
from .parser import (
    ParseResult,
    ancestor_types,
    is_inside_import,
    is_plain_template_literal,
    is_string_node,
    iter_nodes,
    node_text,
)

# ---------------------------------------------------------------------------
# Sensitive identifier patterns (same keywords as legacy + fix_engine pattern)
# ---------------------------------------------------------------------------

_SECRET_NAME_RE = re.compile(
    r"(secret|token|jwt|api[_]?key|password|passwd|apikey|client[_]?secret"
    r"|auth[_]?key|private[_]?key|access[_]?key|credentials?|passphrase)",
    re.IGNORECASE,
)

# Identifiers that look like env-var names or placeholders -- treat as already safe
_ENV_RE = re.compile(r"process\.env\.", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"^<[^>]+>$")  # e.g. <YOUR_API_KEY>

# Values that are clearly not secrets
_ROUTE_PATH_RE = re.compile(r"^/[a-zA-Z0-9/_\-{}:.*?]+$")

# Minimum length of a value to be considered a secret (skip empty / trivial)
_MIN_VALUE_LENGTH = 1


# ---------------------------------------------------------------------------
# Env name derivation (mirrors legacy _to_env_name)
# ---------------------------------------------------------------------------


def _to_env_name(name: str) -> str:
    snake = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    snake = re.sub(r"[^A-Za-z0-9]+", "_", snake)
    return snake.strip("_").upper() or "CONFIG_VALUE"


# ---------------------------------------------------------------------------
# Value safety checks
# ---------------------------------------------------------------------------


def _is_already_env_based(value_node: Any, source_bytes: bytes) -> bool:
    """Return True if the value is a process.env lookup (already fixed)."""
    raw = node_text(value_node, source_bytes)
    return _ENV_RE.search(raw) is not None


def _should_skip_value(value_text: str) -> bool:
    """Return True for values that should never be modified."""
    stripped = value_text.strip("'\"` \t")
    if not stripped or len(stripped) < _MIN_VALUE_LENGTH:
        return True
    if _ROUTE_PATH_RE.match(stripped):
        return True
    if _PLACEHOLDER_RE.match(stripped):
        return True
    return False


def _extract_string_value(node: Any, source_bytes: bytes) -> str | None:
    """Return inner string content for a string or plain template literal node."""
    if is_string_node(node):
        raw = node_text(node, source_bytes)
        # Strip surrounding quotes
        return raw[1:-1] if len(raw) >= 2 else raw
    if is_plain_template_literal(node):
        raw = node_text(node, source_bytes)
        # Strip backticks
        return raw[1:-1] if len(raw) >= 2 else raw
    return None


# ---------------------------------------------------------------------------
# Node inspection helpers
# ---------------------------------------------------------------------------


def _node_is_value_string(node: Any) -> bool:
    return is_string_node(node) or is_plain_template_literal(node)


def _is_inside_call_expression(node: Any) -> bool:
    """Return True if this node is inside a function call (e.g. console.log)."""
    for atype in ancestor_types(node):
        if atype == "call_expression":
            return True
        # Stop at statement boundaries so we don't over-skip
        if atype in (
            "variable_declaration",
            "expression_statement",
            "lexical_declaration",
        ):
            break
    return False


# ---------------------------------------------------------------------------
# Candidate collection
# ---------------------------------------------------------------------------


def _collect_candidates(
    result: ParseResult,
    line_window: tuple[int, int] | None,
) -> list[tuple[str, Any]]:
    """Return (identifier_name, value_node) pairs for all candidate secrets.

    line_window is (start_line_1indexed, end_line_1indexed) or None.
    """
    candidates: list[tuple[str, Any]] = []
    root = result.root_node
    source_bytes = result.source_bytes

    def _in_window(node: Any) -> bool:
        if line_window is None:
            return True
        start_line_0 = node.start_point[0]
        node_line_1 = start_line_0 + 1
        lo = max(1, line_window[0] - 6)
        hi = line_window[1] + 5
        return lo <= node_line_1 <= hi

    for node in iter_nodes(root):
        if not _in_window(node):
            continue

        if node.type == "variable_declarator":
            name_node = node.child_by_field_name("name")
            value_node = node.child_by_field_name("value")
            if name_node and value_node and _node_is_value_string(value_node):
                name = node_text(name_node, source_bytes)
                # Strip TypeScript type annotation suffix (e.g. ": string")
                name = name.split(":")[0].strip()
                candidates.append((name, value_node))

        elif node.type == "pair":
            key_node = node.child_by_field_name("key")
            value_node = node.child_by_field_name("value")
            if key_node and value_node and _node_is_value_string(value_node):
                key = node_text(key_node, source_bytes).strip("'\"` ")
                candidates.append((key, value_node))

        elif node.type in ("public_field_definition", "property_declaration"):
            # Class field: apiKey = "abc"
            name_node = node.child_by_field_name("name")
            value_node = node.child_by_field_name("value")
            if name_node and value_node and _node_is_value_string(value_node):
                name = node_text(name_node, source_bytes).strip("'\"` ")
                candidates.append((name, value_node))

        elif node.type == "assignment_expression":
            left_node = node.child_by_field_name("left")
            right_node = node.child_by_field_name("right")
            if left_node and right_node and _node_is_value_string(right_node):
                # Only match simple identifier assignments, not member expressions
                if left_node.type == "identifier":
                    name = node_text(left_node, source_bytes)
                    candidates.append((name, right_node))

    return candidates


# ---------------------------------------------------------------------------
# Main transform
# ---------------------------------------------------------------------------


def apply_ast_hardcoded_secret(
    source: str,
    language: str,
    finding: dict[str, Any],
    result: ParseResult,
) -> tuple[str, bool]:
    """Apply AST-aware hardcoded secret fix.

    Returns (modified_source, changed_flag).
    Only modifies the FIRST matching candidate to minimise diff size.
    """
    location = primary_location_lines(finding)
    evidence = _evidence_tokens(finding)

    candidates = _collect_candidates(result, location)

    edits: list[SourceEdit] = []

    for name, value_node in candidates:
        if not _SECRET_NAME_RE.search(name) and not _name_in_evidence(name, evidence):
            continue

        value_text = _extract_string_value(value_node, result.source_bytes)
        if value_text is None:
            continue
        if _should_skip_value(value_text):
            continue
        if _is_already_env_based(value_node, result.source_bytes):
            continue
        if is_inside_import(value_node):
            continue
        if _is_inside_call_expression(value_node):
            continue
        # Skip if inside an import-like context via ancestor types
        anc = ancestor_types(value_node)
        if any(a in ("import_statement", "import_declaration", "export_statement") for a in anc):
            continue

        env_name = _to_env_name(name)
        replacement = f'process.env.{env_name} ?? ""'
        edits.append(
            SourceEdit(
                start_byte=value_node.start_byte,
                end_byte=value_node.end_byte,
                replacement=replacement,
            )
        )
        # Only fix the first matching secret per invocation (minimal diff)
        break

    if not edits:
        return source, False

    try:
        modified = apply_edits(source, edits)
    except ValueError:
        return source, False

    return modified, modified != source


# ---------------------------------------------------------------------------
# Evidence helpers (mirrors legacy)
# ---------------------------------------------------------------------------


def _evidence_tokens(finding: dict[str, Any]) -> set[str]:
    evidence = str(finding.get("evidence", "")).lower()
    return {tok for tok in re.findall(r"[a-zA-Z_]{3,}", evidence)}


def _name_in_evidence(name: str, evidence_tokens: set[str]) -> bool:
    if not evidence_tokens:
        return False
    return any(tok in name.lower() for tok in evidence_tokens)
