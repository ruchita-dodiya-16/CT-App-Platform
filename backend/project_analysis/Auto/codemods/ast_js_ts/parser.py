"""Tree-sitter JS/TS parse wrapper for AST codemods.

Provides a thin, stateless parse layer used by all AST codemods in this package.
No Context Graph, no LLM, no network access.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------

_JS_EXTENSIONS: frozenset[str] = frozenset({".js", ".jsx", ".mjs", ".cjs"})
_TS_EXTENSIONS: frozenset[str] = frozenset({".ts", ".tsx"})


def detect_language(file_path: str) -> str | None:
    """Return 'javascript' or 'typescript' from file extension, else None."""
    suffix = Path(file_path).suffix.lower()
    if suffix in _JS_EXTENSIONS:
        return "javascript"
    if suffix in _TS_EXTENSIONS:
        return "typescript"
    return None


# ---------------------------------------------------------------------------
# ParseResult
# ---------------------------------------------------------------------------


@dataclass
class ParseResult:
    """Outcome of parsing one JS/TS source file."""

    source: str
    source_bytes: bytes
    language: str
    tree: Any
    root_node: Any
    has_errors: bool
    error_ranges: list[tuple[int, int]] = field(default_factory=list)

    # Pre-computed line-start byte offsets for O(1) conversions
    _line_starts: list[int] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        if not self._line_starts:
            self._line_starts = _compute_line_starts(self.source_bytes)

    # ------------------------------------------------------------------
    # Coordinate helpers
    # ------------------------------------------------------------------

    def line_col_to_byte_offset(self, line: int, col: int) -> int:
        """Convert 0-based (line, col) to byte offset in source_bytes."""
        if line < 0 or line >= len(self._line_starts):
            return len(self.source_bytes)
        return self._line_starts[line] + col

    def byte_offset_to_line_col(self, offset: int) -> tuple[int, int]:
        """Convert byte offset to 0-based (line, col)."""
        # Binary search for the line
        lo, hi = 0, len(self._line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._line_starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        line = lo
        col = offset - self._line_starts[line]
        return (line, col)

    def node_source(self, node: Any) -> str:
        """Return the source text for an AST node."""
        return self.source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _compute_line_starts(source_bytes: bytes) -> list[int]:
    """Return byte offsets of the start of each line (0-indexed)."""
    starts = [0]
    for i, b in enumerate(source_bytes):
        if b == ord("\n"):
            starts.append(i + 1)
    return starts


def _contains_error_nodes(node: Any) -> bool:
    """Recursively check if any ERROR node exists in the tree."""
    if getattr(node, "type", None) in ("ERROR", "MISSING"):
        return True
    for child in getattr(node, "children", []):
        if _contains_error_nodes(child):
            return True
    return False


def _collect_error_ranges(node: Any) -> list[tuple[int, int]]:
    """Collect (start_byte, end_byte) for all ERROR nodes."""
    ranges: list[tuple[int, int]] = []
    if getattr(node, "type", None) in ("ERROR", "MISSING"):
        ranges.append((node.start_byte, node.end_byte))
    for child in getattr(node, "children", []):
        ranges.extend(_collect_error_ranges(child))
    return ranges


# ---------------------------------------------------------------------------
# Public parse entry point
# ---------------------------------------------------------------------------


def parse_js_ts(source: str, language: str) -> ParseResult | None:
    """Parse JS or TS source text using tree-sitter.

    Returns None only if the tree-sitter library is not installed.
    A result with has_errors=True is returned for invalid syntax;
    callers decide whether to proceed or fall back.
    """
    try:
        from tree_sitter import Parser  # type: ignore
        from tree_sitter_language_pack import get_language  # type: ignore
    except ImportError:
        return None

    lang_tag = "javascript" if language == "javascript" else "typescript"
    try:
        ts_language = get_language(lang_tag)
        parser = Parser(ts_language)
        source_bytes = source.encode("utf-8", errors="replace")
        tree = parser.parse(source_bytes)
        root = tree.root_node
        has_errors = _contains_error_nodes(root)
        error_ranges = _collect_error_ranges(root) if has_errors else []
        return ParseResult(
            source=source,
            source_bytes=source_bytes,
            language=language,
            tree=tree,
            root_node=root,
            has_errors=has_errors,
            error_ranges=error_ranges,
        )
    except Exception as exc:
        logger.debug("tree-sitter parse failed for language=%s: %s", language, exc)
        return None


def parse_file(file_path: str, source: str) -> ParseResult | None:
    """Detect language from path and parse. Returns None if unknown extension."""
    language = detect_language(file_path)
    if language is None:
        return None
    return parse_js_ts(source, language)


# ---------------------------------------------------------------------------
# Tree-walking helpers (shared across codemods)
# ---------------------------------------------------------------------------


def iter_nodes(root: Any):
    """Yield all nodes in depth-first pre-order."""
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))


def node_text(node: Any, source_bytes: bytes) -> str:
    """Extract UTF-8 text for a node from raw bytes."""
    return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def find_first_child_of_type(node: Any, *types: str) -> Any | None:
    """Return first immediate child whose type is in *types."""
    for child in node.children:
        if child.type in types:
            return child
    return None


def find_children_of_type(node: Any, *types: str) -> list[Any]:
    """Return all immediate children whose type is in *types."""
    return [c for c in node.children if c.type in types]


def is_inside_comment(byte_offset: int, root: Any) -> bool:
    """Return True if byte_offset falls inside any comment node."""
    for node in iter_nodes(root):
        if node.type in ("comment", "block_comment"):
            if node.start_byte <= byte_offset < node.end_byte:
                return True
    return False


def is_inside_import(node: Any) -> bool:
    """Walk up the ancestor chain to check if node is inside an import statement."""
    current = node.parent
    while current is not None:
        if current.type in (
            "import_statement",
            "import_declaration",
            "export_statement",
        ):
            return True
        current = current.parent
    return False


def ancestor_types(node: Any) -> list[str]:
    """Return list of ancestor node types from parent to root."""
    types: list[str] = []
    current = node.parent
    while current is not None:
        types.append(current.type)
        current = current.parent
    return types


def is_string_node(node: Any) -> bool:
    """Return True for plain string literals (not template literals with expressions)."""
    return node.type == "string"


def is_plain_template_literal(node: Any) -> bool:
    """Return True for template literals that contain NO template substitutions."""
    if node.type != "template_string":
        return False
    for child in node.children:
        if child.type == "template_substitution":
            return False
    return True


_PRESERVE_CRLF_RE = re.compile(r"\r\n")


def detect_newline_style(source: str) -> str:
    """Return '\\r\\n' if source uses CRLF, else '\\n'."""
    if "\r\n" in source:
        return "\r\n"
    return "\n"
