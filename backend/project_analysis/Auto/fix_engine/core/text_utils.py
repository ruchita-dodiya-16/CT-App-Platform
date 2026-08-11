from __future__ import annotations

import difflib

from .models import TextEdit


def apply_text_edits(code: str, edits: list[TextEdit]) -> str:
    """Apply non-overlapping edits in deterministic order."""
    if not edits:
        return code
    ordered = sorted(edits, key=lambda item: item.start, reverse=True)
    out = code
    for edit in ordered:
        out = out[: edit.start] + edit.replacement + out[edit.end :]
    return out


def unified_patch(original: str, updated: str, file_path: str) -> str:
    original_lines = original.splitlines(keepends=True)
    updated_lines = updated.splitlines(keepends=True)
    diff = difflib.unified_diff(
        original_lines,
        updated_lines,
        fromfile=f"a/{file_path}",
        tofile=f"b/{file_path}",
        lineterm="",
        n=3,
    )
    return "\n".join(diff)
