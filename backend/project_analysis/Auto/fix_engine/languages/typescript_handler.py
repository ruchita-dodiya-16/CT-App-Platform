from __future__ import annotations

from .javascript_handler import JavaScriptHandler


class TypeScriptHandler(JavaScriptHandler):
    language = "typescript"
    tree_sitter_name = "typescript"
