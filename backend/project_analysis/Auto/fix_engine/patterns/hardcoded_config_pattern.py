from __future__ import annotations

import ast
import re

from ..core.interfaces import TransformContext, TransformResult
from ..core.models import FixPatternMetadata, TextEdit, TierHint
from ..languages.python_handler import PythonHandler
from .base_pattern import BaseFixPattern


class HardcodedConfigPattern(BaseFixPattern):
    metadata = FixPatternMetadata(
        id="hardcoded-config-to-env",
        supported_languages=("python", "javascript", "typescript"),
        confidence_score=0.9,
        tier_hint=TierHint.TIER_2,
        title_keywords=("hardcoded", "config", "database", "url"),
        archetypes=("runtime_exposure_mismatch", "configuration_weakness"),
        evidence_regexes=(r"(db|database|api|redis|broker)[_-]?(url|host|port)\s*=",),
    )

    def ast_match(self, context: TransformContext, code: str) -> bool:
        if context.language == "python":
            tree = context.parsed_tree
            if tree is None:
                return False
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Assign)
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                ):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and re.search(
                            r"(config|url|dsn|host|port|redis|database)",
                            target.id,
                            flags=re.IGNORECASE,
                        ):
                            return True
            return False
        return bool(re.search(r"(const|let|var)\s+[A-Za-z_][A-Za-z0-9_]*(Url|URL|Host|Port)\s*=", code))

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
            if not isinstance(node, ast.Assign):
                continue
            if not isinstance(node.value, ast.Constant) or not isinstance(node.value.value, str):
                continue
            config_name = None
            for target in node.targets:
                if isinstance(target, ast.Name) and re.search(
                    r"(config|url|dsn|host|port|redis|database)",
                    target.id,
                    flags=re.IGNORECASE,
                ):
                    config_name = target.id.upper()
                    break
            if not config_name:
                continue
            start = PythonHandler.offset_from_position(code, node.value.lineno - 1, node.value.col_offset)
            end = PythonHandler.offset_from_position(code, node.value.end_lineno - 1, node.value.end_col_offset)  # type: ignore[arg-type]
            replacement = f'os.getenv("{config_name}", "")'
            edits.append(TextEdit(start=start, end=end, replacement=replacement))
        if edits and "import os" not in code:
            edits.append(TextEdit(start=0, end=0, replacement="import os\n"))
        return TransformResult(edits=edits)

    def _transform_js_ts(self, code: str) -> TransformResult:
        edits: list[TextEdit] = []
        pattern = re.compile(
            r"(?P<decl>const|let|var)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*['\"][^'\"]+['\"]\s*;",
            flags=re.MULTILINE,
        )
        for match in pattern.finditer(code):
            name = match.group("name")
            if not re.search(r"(config|url|dsn|host|port|redis|database)", name, flags=re.IGNORECASE):
                continue
            replacement = f'{match.group("decl")} {name} = process.env.{name.upper()} ?? "";'
            edits.append(TextEdit(start=match.start(), end=match.end(), replacement=replacement))
        return TransformResult(edits=edits)
