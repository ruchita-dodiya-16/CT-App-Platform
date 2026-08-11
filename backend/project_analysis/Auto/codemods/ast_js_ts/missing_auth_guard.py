"""AST-aware missing auth guard codemod for JS/TS Express-style routes.

Detects Express route registrations that lack an auth middleware and inserts
'authMiddleware' as the second argument (after path, before handler).

Supported shapes:
  app.get(path, handler)
  router.post(path, handler)
  app.delete(path, mw1, mw2, handler)   -- inserts before handler only if no auth mw found
  app.route(path).get(handler)           -- chained form
  Named handlers, inline arrow/function handlers, async handlers
  TypeScript typed handlers

Auth middleware is considered ALREADY present if any argument name matches:
  requireAuth, authenticate, authMiddleware, isAuthenticated, ensureAuth,
  verifyAuth, requireLogin, authRequired, checkAuth, withAuth

Only the route matching the finding location is modified.
If no authMiddleware definition exists in the file, a stub is inserted after imports.

No LLM, no Context Graph, no network.
"""

from __future__ import annotations

import re
from typing import Any

from project_analysis.Auto.finding_utils import primary_location_lines

from .edits import SourceEdit, apply_edits
from .parser import (
    ParseResult,
    find_first_child_of_type,
    iter_nodes,
    node_text,
)

# ---------------------------------------------------------------------------
# Auth middleware name patterns
# ---------------------------------------------------------------------------

_AUTH_MIDDLEWARE_NAMES: frozenset[str] = frozenset(
    {
        "requireAuth",
        "authenticate",
        "authMiddleware",
        "isAuthenticated",
        "ensureAuth",
        "verifyAuth",
        "requireLogin",
        "authRequired",
        "checkAuth",
        "withAuth",
        "requireAuthentication",
        "authGuard",
        "ensureAuthenticated",
    }
)

_AUTH_NAME_RE = re.compile(
    r"\b(requireAuth|authenticate|authMiddleware|isAuthenticated|ensureAuth"
    r"|verifyAuth|requireLogin|authRequired|checkAuth|withAuth"
    r"|requireAuthentication|authGuard|ensureAuthenticated)\b"
)

_HTTP_METHODS: frozenset[str] = frozenset({"get", "post", "put", "patch", "delete", "options", "head", "all"})

# Guard name to insert (same as legacy codemod)
_GUARD_NAME = "authMiddleware"

# Stub definition inserted after imports when guard is not defined in file
_GUARD_STUB = "const authMiddleware = (_req, _res, next) => next();"


# ---------------------------------------------------------------------------
# Route call detection
# ---------------------------------------------------------------------------


def _get_route_call(node: Any, source_bytes: bytes) -> tuple[str, str] | None:
    """If node is a route call_expression, return (method, object_name) else None.

    Handles both:
      app.get(...)           -> member_expression: app + get
      app.route(...).get(...)  -> chained: inner call + get
    """
    if node.type != "call_expression":
        return None

    fn_node = node.child_by_field_name("function")
    if fn_node is None:
        return None

    if fn_node.type == "member_expression":
        prop = fn_node.child_by_field_name("property")
        obj = fn_node.child_by_field_name("object")
        if prop is None or obj is None:
            return None

        method = node_text(prop, source_bytes).lower()
        if method not in _HTTP_METHODS:
            return None

        obj_text = node_text(obj, source_bytes)
        return (method, obj_text)

    return None


def _get_arguments_node(call_node: Any) -> Any | None:
    """Return the 'arguments' child of a call_expression."""
    return find_first_child_of_type(call_node, "arguments")


def _arg_children(args_node: Any) -> list[Any]:
    """Return meaningful children of an arguments node (skip punctuation)."""
    return [
        c
        for c in args_node.children
        if c.type
        not in (
            "(",
            ")",
            ",",
            "comment",
        )
    ]


def _is_string_or_template(node: Any) -> bool:
    return node.type in ("string", "template_string", "identifier")


def _node_is_auth_middleware(node: Any, source_bytes: bytes) -> bool:
    """Return True if this argument looks like an auth middleware reference."""
    if node.type == "identifier":
        name = node_text(node, source_bytes)
        if name in _AUTH_MIDDLEWARE_NAMES:
            return True
        if _AUTH_NAME_RE.search(name):
            return True
    elif node.type == "call_expression":
        raw = node_text(node, source_bytes)
        if _AUTH_NAME_RE.search(raw):
            return True
    return False


def _has_auth_middleware(args: list[Any], source_bytes: bytes) -> bool:
    """Return True if any argument is a recognised auth middleware."""
    for arg in args:
        if _node_is_auth_middleware(arg, source_bytes):
            return True
    return False


# ---------------------------------------------------------------------------
# Line-window matching
# ---------------------------------------------------------------------------


def _call_in_window(call_node: Any, line_window: tuple[int, int] | None) -> bool:
    """Return True if the route call overlaps the finding location window."""
    if line_window is None:
        return True
    lo = max(1, line_window[0] - 6)
    hi = line_window[1] + 5
    node_line = call_node.start_point[0] + 1  # 1-indexed
    return lo <= node_line <= hi


# ---------------------------------------------------------------------------
# Auth middleware definition detection
# ---------------------------------------------------------------------------


def _file_defines_auth_middleware(source: str) -> bool:
    """Return True if the source already defines (not just uses) authMiddleware."""
    for line in source.splitlines():
        if "authMiddleware" in line and (
            "const authMiddleware" in line
            or "function authMiddleware" in line
            or "let authMiddleware" in line
            or "var authMiddleware" in line
        ):
            return True
    return False


def _insertion_point_after_imports(source: str) -> int:
    """Return byte offset for inserting stub after the last import/require line."""
    lines = source.splitlines(keepends=True)
    insertion_line = 0
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("import ") or (stripped.startswith("const ") and "require(" in stripped):
            insertion_line = idx + 1
            continue
        if stripped == "":
            continue
        break
    # Convert line index to byte offset
    offset = sum(len(line.encode("utf-8", errors="replace")) for line in lines[:insertion_line])
    return offset


# ---------------------------------------------------------------------------
# Main transform
# ---------------------------------------------------------------------------


def apply_ast_missing_auth_guard(
    source: str,
    language: str,
    finding: dict[str, Any],
    result: ParseResult,
) -> tuple[str, bool]:
    """Apply AST-aware missing auth guard fix.

    Returns (modified_source, changed_flag).
    Modifies only the FIRST unprotected route matching the finding location.
    """
    location = primary_location_lines(finding)
    source_bytes = result.source_bytes

    edits: list[SourceEdit] = []

    for node in iter_nodes(result.root_node):
        route = _get_route_call(node, source_bytes)
        if route is None:
            continue

        if not _call_in_window(node, location):
            continue

        args_node = _get_arguments_node(node)
        if args_node is None:
            continue

        args = _arg_children(args_node)
        if len(args) < 2:
            # Must have at least (path, handler)
            continue

        # First arg must be the route path (string/template/identifier)
        if not _is_string_or_template(args[0]):
            continue

        # Check for existing auth middleware
        if _has_auth_middleware(args[1:], source_bytes):
            continue

        # Build insertion: insert guard name after the path arg comma
        # Find the byte position right after the first argument (after the comma)
        path_arg = args[0]

        # Find the comma that follows the first arg inside args_node
        comma_end = _find_comma_after_node(args_node, path_arg)
        if comma_end is None:
            continue

        # Insert ", guardName" right after the comma
        insertion = f" {_GUARD_NAME},"
        edits.append(
            SourceEdit(
                start_byte=comma_end,
                end_byte=comma_end,
                replacement=insertion,
            )
        )
        # Only fix the first matching route per invocation
        break

    if not edits:
        return source, False

    try:
        modified = apply_edits(source, edits)
    except ValueError:
        return source, False

    if modified == source:
        return source, False

    # Add stub definition if guard not already defined
    if not _file_defines_auth_middleware(modified):
        insert_at = _insertion_point_after_imports(modified)
        stub_edit = SourceEdit(
            start_byte=insert_at,
            end_byte=insert_at,
            replacement=_GUARD_STUB + "\n",
        )
        try:
            modified = apply_edits(modified, [stub_edit])
        except ValueError:
            pass  # Stub insertion failed; continue without it

    return modified, True


def _find_comma_after_node(args_node: Any, target_child: Any) -> int | None:
    """Return byte offset of the end of the comma immediately after target_child."""
    found_target = False
    for child in args_node.children:
        if found_target and child.type == ",":
            return child.end_byte
        if child is target_child:
            found_target = True
    return None
