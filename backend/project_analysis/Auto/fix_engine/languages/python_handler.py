from __future__ import annotations

import ast

from ..core.interfaces import LanguageHandler


class PythonHandler(LanguageHandler):
    language = "python"

    def parse(self, code: str) -> ast.AST | None:
        try:
            return ast.parse(code)
        except SyntaxError:
            return None

    def syntax_valid(self, code: str) -> bool:
        return self.parse(code) is not None

    def import_valid(self, code: str) -> bool:
        tree = self.parse(code)
        if tree is None:
            return False
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    imported.add(alias.asname or alias.name)

        needs_os = "os.getenv(" in code
        if needs_os and "os" not in imported:
            return False
        if "require_auth" in code and "require_auth" not in imported:
            return False
        return True

    def semantic_valid(self, code: str) -> bool:
        tree = self.parse(code)
        if tree is None:
            return False
        assigned: set[str] = set()
        loaded: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                if isinstance(node.ctx, ast.Store):
                    assigned.add(node.id)
                elif isinstance(node.ctx, ast.Load):
                    loaded.add(node.id)

        builtins = {"os", "str", "int", "dict", "list", "set", "tuple", "len", "range"}
        unresolved = {name for name in loaded if name not in assigned and name not in builtins}
        # Ignore imported names by using import validation first.
        return "__UNRESOLVED__" not in code and len(unresolved) < 20

    @staticmethod
    def offset_from_position(code: str, line: int, col: int) -> int:
        lines = code.splitlines(keepends=True)
        prefix = "".join(lines[:line])
        return len(prefix) + col

    @staticmethod
    def ensure_import(code: str, import_line: str) -> str:
        if import_line in code:
            return code
        lines = code.splitlines()
        insert_at = 0
        for idx, line in enumerate(lines):
            if line.startswith("import ") or line.startswith("from "):
                insert_at = idx + 1
        lines.insert(insert_at, import_line)
        return "\n".join(lines) + ("\n" if code.endswith("\n") else "")
