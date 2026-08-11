from __future__ import annotations

from ..core.interfaces import FixPattern, TransformContext
from ..core.text_utils import apply_text_edits, unified_patch


class TransformationEngine:
    def apply(self, pattern: FixPattern, context: TransformContext, code: str) -> tuple[str, str]:
        transform_result = pattern.transform(context, code)
        updated = apply_text_edits(code, transform_result.edits)
        patch = unified_patch(code, updated, context.file_path)
        return updated, patch
