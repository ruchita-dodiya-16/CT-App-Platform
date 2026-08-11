from __future__ import annotations

import re
from typing import Any

from ..core.interfaces import LanguageHandler


class TreeSitterLanguageHandler(LanguageHandler):
    """Base helper for tree-sitter backed languages."""

    tree_sitter_name: str

    def _get_parser(self) -> Any | None:
        try:
            from tree_sitter_language_pack import get_parser  # type: ignore

            return get_parser(self.tree_sitter_name)
        except Exception:
            return None

    def parse(self, code: str) -> Any | None:
        parser = self._get_parser()
        if parser is None:
            return None
        return parser.parse(code.encode("utf-8"))

    def syntax_valid(self, code: str) -> bool:
        tree = self.parse(code)
        if tree is None:
            return True
        return not self._contains_error_nodes(tree.root_node)

    def _contains_error_nodes(self, node: Any) -> bool:
        if getattr(node, "type", None) == "ERROR":
            return True
        for child in getattr(node, "children", []):
            if self._contains_error_nodes(child):
                return True
        return False

    def import_valid(self, code: str) -> bool:
        # Deterministic sanity checks to avoid clearly broken imports.
        bad_patterns = (
            r"^\s*import\s*\{\s*\}\s*from",
            r"^\s*from\s+['\"][^'\"]+['\"]\s*;\s*$",
        )
        return not any(re.search(pattern, code, flags=re.MULTILINE) for pattern in bad_patterns)

    def semantic_valid(self, code: str) -> bool:
        # Basic semantic checks only (no project-wide type checking).
        placeholders = ("TODO_FIXME", "__UNRESOLVED__", "undefined_variable_placeholder")
        return not any(item in code for item in placeholders)
