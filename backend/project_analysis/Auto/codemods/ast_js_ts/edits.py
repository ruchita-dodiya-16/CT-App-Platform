"""Byte-offset-based edit primitives for JS/TS AST codemods.

Edits are applied in reverse byte-offset order to avoid offset corruption.
No Context Graph, no LLM, no network.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..base import to_unified_diff
from .parser import detect_newline_style

# ---------------------------------------------------------------------------
# Edit primitive
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceEdit:
    """Replace bytes [start_byte, end_byte) in the source with replacement text."""

    start_byte: int
    end_byte: int
    replacement: str

    def __post_init__(self) -> None:
        if self.start_byte < 0:
            raise ValueError(f"start_byte must be >= 0, got {self.start_byte}")
        if self.end_byte < self.start_byte:
            raise ValueError(f"end_byte {self.end_byte} < start_byte {self.start_byte}")


# ---------------------------------------------------------------------------
# Overlap detection
# ---------------------------------------------------------------------------


def _edits_overlap(a: SourceEdit, b: SourceEdit) -> bool:
    """Return True if two edits touch the same byte range."""
    return a.start_byte < b.end_byte and b.start_byte < a.end_byte


def _validate_no_overlaps(edits: list[SourceEdit]) -> None:
    """Raise ValueError if any two edits overlap."""
    sorted_edits = sorted(edits, key=lambda e: e.start_byte)
    for i in range(len(sorted_edits) - 1):
        if _edits_overlap(sorted_edits[i], sorted_edits[i + 1]):
            raise ValueError(
                f"Overlapping edits: [{sorted_edits[i].start_byte},"
                f"{sorted_edits[i].end_byte}) and "
                f"[{sorted_edits[i + 1].start_byte},{sorted_edits[i + 1].end_byte})"
            )


# ---------------------------------------------------------------------------
# Edit application
# ---------------------------------------------------------------------------


def apply_edits(source: str, edits: list[SourceEdit]) -> str:
    """Apply edits to source in reverse byte-offset order.

    Returns the modified source string. Newline style is preserved:
    if the original uses CRLF the result is normalized back to CRLF.

    Raises ValueError on overlapping edits.
    """
    if not edits:
        return source

    _validate_no_overlaps(edits)

    newline_style = detect_newline_style(source)

    # Work in UTF-8 bytes
    source_bytes = source.encode("utf-8", errors="replace")
    # Sort descending by start_byte so later edits don't shift earlier offsets
    sorted_edits = sorted(edits, key=lambda e: e.start_byte, reverse=True)

    result = bytearray(source_bytes)
    for edit in sorted_edits:
        replacement_bytes = edit.replacement.encode("utf-8", errors="replace")
        result[edit.start_byte : edit.end_byte] = replacement_bytes

    modified = result.decode("utf-8", errors="replace")

    # Restore original newline style if CRLF
    if newline_style == "\r\n":
        # Normalise to LF first then back to CRLF to avoid double-CRLF
        modified = modified.replace("\r\n", "\n").replace("\n", "\r\n")

    return modified


# ---------------------------------------------------------------------------
# Diff generation helper
# ---------------------------------------------------------------------------


def make_diff(original: str, modified: str, file_path: str) -> str:
    """Generate unified diff string using shared base helper."""
    return to_unified_diff(original, modified, file_path)


# ---------------------------------------------------------------------------
# Indentation helpers
# ---------------------------------------------------------------------------


def leading_whitespace(line: str) -> str:
    """Return the leading whitespace of a source line."""
    stripped = line.lstrip()
    return line[: len(line) - len(stripped)]


def extract_indent_from_byte_offset(source: str, byte_offset: int) -> str:
    """Return the indentation of the line that contains byte_offset."""
    source_bytes = source.encode("utf-8", errors="replace")
    # Walk backwards to find start of line
    pos = byte_offset
    while pos > 0 and source_bytes[pos - 1] not in (ord("\n"), ord("\r")):
        pos -= 1
    line_start = pos
    # Walk forward collecting whitespace
    indent_bytes = bytearray()
    i = line_start
    while i < len(source_bytes) and source_bytes[i] in (ord(" "), ord("\t")):
        indent_bytes.append(source_bytes[i])
        i += 1
    return indent_bytes.decode("utf-8")
