"""
Diff normalizer — parses unified diffs into structured data.

Handles standard unified diff format (``diff --git``, ``@@`` hunks) and
degrades gracefully for non-standard or raw code input.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

_DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)$")
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_FILE_A_RE = re.compile(r"^--- (?:a/)?(.+)$")
_FILE_B_RE = re.compile(r"^\+\+\+ (?:b/)?(.+)$")

MAX_DIFF_CHARS = 200_000


@dataclass
class DiffHunk:
    """One hunk (``@@`` block) within a file diff."""

    old_start: int
    new_start: int
    added_lines: list[str] = field(default_factory=list)
    removed_lines: list[str] = field(default_factory=list)
    context_lines: list[str] = field(default_factory=list)

    @property
    def changes(self) -> int:
        return len(self.added_lines) + len(self.removed_lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "old_start": self.old_start,
            "new_start": self.new_start,
            "added": len(self.added_lines),
            "removed": len(self.removed_lines),
            "changes": self.changes,
        }


@dataclass
class FileDiff:
    """Diff data for a single file."""

    path: str
    hunks: list[DiffHunk] = field(default_factory=list)
    is_new: bool = False
    is_deleted: bool = False

    @property
    def total_added(self) -> int:
        return sum(len(h.added_lines) for h in self.hunks)

    @property
    def total_removed(self) -> int:
        return sum(len(h.removed_lines) for h in self.hunks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "hunks": [h.to_dict() for h in self.hunks],
            "is_new": self.is_new,
            "is_deleted": self.is_deleted,
            "total_added": self.total_added,
            "total_removed": self.total_removed,
        }


@dataclass
class NormalizedDiff:
    """Structured representation of a full diff payload."""

    files: list[FileDiff] = field(default_factory=list)
    raw_text: str = ""
    truncated: bool = False

    @property
    def file_paths(self) -> list[str]:
        return [f.path for f in self.files]

    @property
    def file_count(self) -> int:
        return len(self.files)

    @property
    def total_changes(self) -> int:
        return sum(f.total_added + f.total_removed for f in self.files)

    def to_dict(self) -> dict[str, Any]:
        return {
            "files": [f.to_dict() for f in self.files],
            "file_paths": self.file_paths,
            "file_count": self.file_count,
            "total_changes": self.total_changes,
            "truncated": self.truncated,
        }


def normalize_diff(raw_diff: str) -> NormalizedDiff:
    """Parse a unified diff string into structured ``NormalizedDiff``.

    If the input is not recognized as a unified diff, it is treated as a
    single-file raw code block (useful when hooks send plain code).
    """
    if not raw_diff or not raw_diff.strip():
        return NormalizedDiff(raw_text="")

    truncated = False
    text = raw_diff
    if len(text) > MAX_DIFF_CHARS:
        text = text[:MAX_DIFF_CHARS]
        truncated = True

    lines = text.splitlines()

    if _looks_like_unified_diff(lines):
        files = _parse_unified_diff(lines)
    else:
        files = [
            FileDiff(
                path="(inline)",
                hunks=[
                    DiffHunk(old_start=0, new_start=0, added_lines=lines),
                ],
            )
        ]

    return NormalizedDiff(
        files=files,
        raw_text=text,
        truncated=truncated,
    )


def _looks_like_unified_diff(lines: list[str]) -> bool:
    for line in lines[:30]:
        if line.startswith("diff --git") or line.startswith("--- ") or _HUNK_RE.match(line):
            return True
    return False


def _parse_unified_diff(lines: list[str]) -> list[FileDiff]:
    files: list[FileDiff] = []
    current_file: FileDiff | None = None
    current_hunk: DiffHunk | None = None

    for line in lines:
        header_m = _DIFF_HEADER_RE.match(line)
        if header_m:
            if current_file is not None:
                if current_hunk is not None:
                    current_file.hunks.append(current_hunk)
                files.append(current_file)
            current_file = FileDiff(path=header_m.group(2))
            current_hunk = None
            continue

        file_b_m = _FILE_B_RE.match(line)
        if file_b_m:
            path = file_b_m.group(1)
            if path == "/dev/null" and current_file:
                current_file.is_deleted = True
            elif current_file:
                current_file.path = path
            elif path != "/dev/null":
                current_file = FileDiff(path=path)
            continue

        file_a_m = _FILE_A_RE.match(line)
        if file_a_m:
            path = file_a_m.group(1)
            if path == "/dev/null" and current_file:
                current_file.is_new = True
            continue

        hunk_m = _HUNK_RE.match(line)
        if hunk_m:
            if current_hunk is not None and current_file is not None:
                current_file.hunks.append(current_hunk)
            current_hunk = DiffHunk(
                old_start=int(hunk_m.group(1)),
                new_start=int(hunk_m.group(2)),
            )
            continue

        if current_hunk is not None:
            if line.startswith("+"):
                current_hunk.added_lines.append(line[1:])
            elif line.startswith("-"):
                current_hunk.removed_lines.append(line[1:])
            else:
                current_hunk.context_lines.append(line.lstrip(" "))

    if current_hunk is not None and current_file is not None:
        current_file.hunks.append(current_hunk)
    if current_file is not None:
        files.append(current_file)

    return files
