from __future__ import annotations

import ast
import re

from ..core.interfaces import TransformContext, TransformResult
from ..core.models import FixPatternMetadata, TextEdit, TierHint
from ..languages.python_handler import PythonHandler
from .base_pattern import BaseFixPattern


class WildcardCorsPattern(BaseFixPattern):
    metadata = FixPatternMetadata(
        id="cors-wildcard-to-restricted-origins",
        supported_languages=("python", "javascript", "typescript"),
        confidence_score=0.93,
        tier_hint=TierHint.TIER_1,
        title_keywords=("cors", "wildcard", "origins"),
        archetypes=("runtime_exposure_mismatch", "network_boundary_misconfig"),
        evidence_regexes=(r"allow_origins\s*=\s*\[\s*['\"]\*['\"]\s*\]", r"origin\s*:\s*['\"]\*['\"]"),
    )

    def ast_match(self, context: TransformContext, code: str) -> bool:
        if context.language == "python":
            tree = context.parsed_tree
            if tree is None:
                return False
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg == "allow_origins":
                        if isinstance(keyword.value, ast.List) and any(
                            isinstance(el, ast.Constant) and el.value == "*" for el in keyword.value.elts
                        ):
                            return True
                        if isinstance(keyword.value, ast.Constant) and keyword.value.value == "*":
                            return True
            return False
        return bool(re.search(r"origin\s*:\s*['\"]\*['\"]", code))

    def transform(self, context: TransformContext, code: str) -> TransformResult:
        if context.language == "python":
            tree = context.parsed_tree
            if tree is None:
                return TransformResult(edits=[])
            edits: list[TextEdit] = []
            replacement = (
                'os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if os.getenv("CORS_ALLOWED_ORIGINS") else []'
            )
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg != "allow_origins":
                        continue
                    start = PythonHandler.offset_from_position(code, keyword.value.lineno - 1, keyword.value.col_offset)
                    end = PythonHandler.offset_from_position(
                        code, keyword.value.end_lineno - 1, keyword.value.end_col_offset
                    )  # type: ignore[arg-type]
                    edits.append(TextEdit(start=start, end=end, replacement=replacement))
            if edits and "import os" not in code:
                edits.append(TextEdit(start=0, end=0, replacement="import os\n"))
            return TransformResult(edits=edits)

        edits: list[TextEdit] = []
        for match in re.finditer(r"origin\s*:\s*['\"]\*['\"]", code):
            edits.append(
                TextEdit(
                    start=match.start(),
                    end=match.end(),
                    replacement='origin: (process.env.CORS_ALLOWED_ORIGINS?.split(",") ?? [])',
                )
            )
        return TransformResult(edits=edits)
