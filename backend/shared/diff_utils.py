"""Unified-diff parsing and patch normalisation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class DiffHunk:
    """Represents a single hunk from a unified diff."""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[str] = field(default_factory=list)


@dataclass
class FileDiff:
    """Represents the diff for a single file."""

    old_path: str
    new_path: str
    hunks: list[DiffHunk] = field(default_factory=list)
    is_new: bool = False
    is_deleted: bool = False
    is_renamed: bool = False


_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_unified_diff(diff_text: str) -> list[FileDiff]:
    """Parse a unified diff string into structured :class:`FileDiff` objects."""
    files: list[FileDiff] = []
    current_file: FileDiff | None = None
    current_hunk: DiffHunk | None = None

    for line in diff_text.splitlines():
        if line.startswith("diff --git"):
            current_file = FileDiff(old_path="", new_path="")
            files.append(current_file)
            current_hunk = None
            continue

        if current_file is None:
            continue

        if line.startswith("--- a/"):
            current_file.old_path = line[6:]
        elif line.startswith("--- /dev/null"):
            current_file.old_path = "/dev/null"
            current_file.is_new = True
        elif line.startswith("+++ b/"):
            current_file.new_path = line[6:]
        elif line.startswith("+++ /dev/null"):
            current_file.new_path = "/dev/null"
            current_file.is_deleted = True
        elif line.startswith("rename from"):
            current_file.is_renamed = True
        else:
            m = _HUNK_HEADER.match(line)
            if m:
                current_hunk = DiffHunk(
                    old_start=int(m.group(1)),
                    old_count=int(m.group(2) or 1),
                    new_start=int(m.group(3)),
                    new_count=int(m.group(4) or 1),
                )
                current_file.hunks.append(current_hunk)
            elif current_hunk is not None:
                current_hunk.lines.append(line)

    return files


def added_lines(diff: FileDiff) -> list[str]:
    """Return lines that were added (start with '+')."""
    result: list[str] = []
    for hunk in diff.hunks:
        for line in hunk.lines:
            if line.startswith("+") and not line.startswith("+++"):
                result.append(line[1:])
    return result


def removed_lines(diff: FileDiff) -> list[str]:
    """Return lines that were removed (start with '-')."""
    result: list[str] = []
    for hunk in diff.hunks:
        for line in hunk.lines:
            if line.startswith("-") and not line.startswith("---"):
                result.append(line[1:])
    return result


def commentable_lines(diff: FileDiff) -> set[int]:
    """Return the set of new-side line numbers that can carry an inline comment.

    GitHub only accepts inline review comments on lines that are part of the
    PR's unified diff — that is, the added ('+') and context (' ') lines in
    each hunk's new side.  Removed ('-') lines have no new-side line number.
    """
    lines: set[int] = set()
    for hunk in diff.hunks:
        new_line = hunk.new_start
        for raw in hunk.lines:
            if not raw:
                # Empty line inside a hunk still counts as context.
                lines.add(new_line)
                new_line += 1
                continue
            if raw.startswith("+++") or raw.startswith("---"):
                # File-header bleed-through — should not happen inside hunks
                # but guard defensively.
                continue
            if raw.startswith("\\"):
                # '\ No newline at end of file' marker — no line number.
                continue
            if raw.startswith("-"):
                # Removed line — does not advance the new-side counter.
                continue
            if raw.startswith("+") or raw.startswith(" "):
                lines.add(new_line)
                new_line += 1
                continue
            # Unknown prefix — skip but don't advance.
    return lines


def commentable_line_map(diff_text: str) -> dict[str, set[int]]:
    """Parse a unified diff and return ``{new_path: {commentable_lines}}``.

    Deleted files are excluded (no new-side content).  For renames and new
    files, ``new_path`` is used as the key.
    """
    result: dict[str, set[int]] = {}
    for file_diff in parse_unified_diff(diff_text):
        if file_diff.is_deleted:
            continue
        path = file_diff.new_path
        if not path or path == "/dev/null":
            continue
        result.setdefault(path, set()).update(commentable_lines(file_diff))
    return result


def _snap_to_nearest_diff_line(allowed: set[int], target: int) -> int:
    if target in allowed:
        return target
    before = [line for line in allowed if line <= target]
    after = [line for line in allowed if line > target]
    best = max(before) if before else None
    if after:
        candidate = min(after)
        if best is None or (candidate - target) < (target - best):
            best = candidate
    return best if best is not None else min(allowed)


def filter_comments_to_diff(
    comments: list[dict],
    pr_diff: str,
    *,
    repo_full_name: str,
    pr_number: int,
) -> tuple[list[dict], list[dict]]:
    del repo_full_name, pr_number
    if not comments:
        return [], []
    if not pr_diff:
        return list(comments), []
    try:
        line_map = commentable_line_map(pr_diff)
    except Exception:
        return list(comments), []
    if not line_map:
        return [], list(comments)
    inline: list[dict] = []
    orphaned: list[dict] = []
    for comment in comments:
        path = comment.get("path") or ""
        line = comment.get("line")
        if not path or not isinstance(line, int):
            continue
        allowed = line_map.get(path)
        if not allowed:
            orphaned.append(comment)
            continue
        snapped_line = _snap_to_nearest_diff_line(allowed, line)
        if snapped_line != line:
            comment = dict(comment)
            comment["line"] = snapped_line
            comment.pop("start_line", None)
        inline.append(comment)
    return inline, orphaned
