from __future__ import annotations

import ast
import re

from ..core.interfaces import TransformContext, TransformResult
from ..core.models import FixPatternMetadata, TextEdit, TierHint
from ..languages.python_handler import PythonHandler
from .base_pattern import BaseFixPattern


class MissingAuthCheckPattern(BaseFixPattern):
    metadata = FixPatternMetadata(
        id="missing-auth-check-insert-guard",
        supported_languages=("python", "javascript", "typescript"),
        confidence_score=0.88,
        tier_hint=TierHint.TIER_2,
        title_keywords=("missing", "auth", "authorization", "middleware"),
        archetypes=("missing_authorization", "access_control_bypass"),
        evidence_regexes=(r"missing auth", r"unprotected endpoint", r"no auth"),
    )

    def ast_match(self, context: TransformContext, code: str) -> bool:
        if context.language == "python":
            tree = context.parsed_tree
            if tree is None:
                return False
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and self._is_route_function(node) and not self._has_auth(node):
                    return True
            return False
        return bool(re.search(r"(app|router)\.(get|post|put|delete|patch)\(", code))

    def transform(self, context: TransformContext, code: str) -> TransformResult:
        if context.language == "python":
            return self._transform_python(context, code)
        return self._transform_js_ts(code)

    def _transform_python(self, context: TransformContext, code: str) -> TransformResult:
        tree = context.parsed_tree
        if tree is None:
            return TransformResult(edits=[])
        edits: list[TextEdit] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            if not self._is_route_function(node) or self._has_auth(node):
                continue
            start = PythonHandler.offset_from_position(code, node.lineno - 1, 0)
            edits.append(TextEdit(start=start, end=start, replacement="@require_auth\n"))

        if not edits:
            return TransformResult(edits=[])
        if "require_auth" not in code:
            edits.append(TextEdit(start=0, end=0, replacement="from security.auth import require_auth\n"))
        return TransformResult(edits=edits)

    def _transform_js_ts(self, code: str) -> TransformResult:
        edits: list[TextEdit] = []
        route_pattern = re.compile(
            r"(?P<prefix>(app|router)\.(get|post|put|delete|patch)\(\s*[^,]+,\s*)(?P<handler>[A-Za-z_][A-Za-z0-9_]*)\s*\)",
            flags=re.MULTILINE,
        )
        for match in route_pattern.finditer(code):
            if "requireAuth" in match.group(0):
                continue
            replacement = f"{match.group('prefix')}requireAuth, {match.group('handler')})"
            edits.append(TextEdit(start=match.start(), end=match.end(), replacement=replacement))
        if edits and "requireAuth" not in code:
            edits.append(TextEdit(start=0, end=0, replacement='import { requireAuth } from "./security/auth";\n'))
        return TransformResult(edits=edits)

    @staticmethod
    def _is_route_function(node: ast.FunctionDef) -> bool:
        for decorator in node.decorator_list:
            if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute):
                if decorator.func.attr in {"get", "post", "put", "patch", "delete"}:
                    return True
        return False

    @staticmethod
    def _has_auth(node: ast.FunctionDef) -> bool:
        auth_markers = {"require_auth", "auth_required", "login_required"}
        for decorator in node.decorator_list:
            if isinstance(decorator, ast.Name) and decorator.id in auth_markers:
                return True
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Name)
                and decorator.func.id in auth_markers
            ):
                return True
        return False
