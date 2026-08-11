from __future__ import annotations

import re
from typing import Any

from .base import TreeSitterLanguageHandler


class JavaScriptHandler(TreeSitterLanguageHandler):
    language = "javascript"
    tree_sitter_name = "javascript"

    def find_local_storage_calls(self, code: str) -> list[tuple[int, int, str]]:
        matches: list[tuple[int, int, str]] = []
        for match in re.finditer(
            r"localStorage\.setItem\(\s*['\"]token['\"]\s*,\s*([^)]+)\)",
            code,
            flags=re.MULTILINE,
        ):
            matches.append((match.start(), match.end(), match.group(1).strip()))
        return matches

    def ensure_import(self, code: str, import_line: str) -> str:
        if import_line in code:
            return code
        lines = code.splitlines()
        insert_at = 0
        for idx, line in enumerate(lines):
            if line.startswith("import "):
                insert_at = idx + 1
        lines.insert(insert_at, import_line)
        return "\n".join(lines) + ("\n" if code.endswith("\n") else "")

    def first_route_call_span(self, code: str) -> tuple[int, int] | None:
        pattern = r"(app|router)\.(get|post|put|delete|patch)\([^)]*\)"
        match = re.search(pattern, code, flags=re.MULTILINE)
        if not match:
            return None
        return (match.start(), match.end())

    def parse(self, code: str) -> Any | None:
        return super().parse(code)
