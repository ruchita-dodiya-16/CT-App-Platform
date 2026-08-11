"""Unified diff apply — shared by engine and validation (single source of truth)."""

from __future__ import annotations

import os
import re
from pathlib import PurePosixPath


def apply_unified_diff(original_code: str, diff_text: str) -> str | None:
    """
    Apply a unified diff to original source. Empty/whitespace diff returns original unchanged.
    Returns None if the diff is malformed or cannot be applied.
    """
    if not (diff_text or "").strip():
        return original_code
    original_lines = original_code.splitlines(keepends=True)
    output: list[str] = []
    src_index = 0
    lines = diff_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("---") or line.startswith("+++"):
            i += 1
            continue
        if not line.startswith("@@"):
            i += 1
            continue
        match = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
        if not match:
            return None
        old_start = int(match.group(1)) - 1
        if old_start < src_index:
            return None
        output.extend(original_lines[src_index:old_start])
        src_index = old_start
        i += 1
        while i < len(lines) and not lines[i].startswith("@@"):
            hunk_line = lines[i]
            if hunk_line.startswith("\\"):
                i += 1
                continue
            if not hunk_line:
                hunk_prefix = " "
                payload = ""
            else:
                hunk_prefix = hunk_line[0]
                payload = hunk_line[1:]
            if hunk_prefix == " ":
                if src_index >= len(original_lines):
                    return None
                output.append(original_lines[src_index])
                src_index += 1
            elif hunk_prefix == "-":
                if src_index >= len(original_lines):
                    return None
                src_index += 1
            elif hunk_prefix == "+":
                output.append(payload + "\n")
            else:
                return None
            i += 1
    output.extend(original_lines[src_index:])
    return "".join(output)


def verify_diff_matches_modified(original_code: str, modified_code: str, diff: str) -> bool:
    """True iff applying diff to original yields modified exactly."""
    applied = apply_unified_diff(original_code, diff)
    if applied is None:
        return False
    return applied == modified_code


# ---------------------------------------------------------------------------
# Multi-file diff utilities
# ---------------------------------------------------------------------------

_DIFF_FILE_HEADER_RE = re.compile(r"^(?:--- a?/|--- b?/|\+\+\+ a?/|\+\+\+ b?/|diff --git )")


def split_multi_file_diff(diff_text: str) -> list[tuple[str, str]]:
    """Split a concatenated multi-file unified diff into per-file sections.

    Returns a list of (file_path, file_diff_text) pairs, one per file.
    The `file_path` is the target path from the `+++ b/` header.
    File diffs that have no `+++ ` header are skipped.
    """
    if not diff_text or not diff_text.strip():
        return []

    sections: list[tuple[str, str]] = []
    current_lines: list[str] = []
    current_path: str | None = None

    def _flush() -> None:
        if current_path and current_lines:
            sections.append((current_path, "\n".join(current_lines)))

    pending_minus: str | None = None  # buffered "--- " line waiting for "+++"

    for line in diff_text.splitlines():
        # Detect start of a new file section
        if line.startswith("diff --git "):
            # Git diff header: flush current section and buffer
            _flush()
            current_lines = [line]
            current_path = None
            pending_minus = None
            continue
        if line.startswith("--- "):
            # Buffer the "---" line; flush only when we see the "+++ " that follows
            if current_path is not None:
                # Entering a new file section — flush what we have
                _flush()
                current_lines = []
                current_path = None
            pending_minus = line
            continue
        if line.startswith("+++ "):
            _flush()
            current_lines = []
            if pending_minus:
                current_lines.append(pending_minus)
                pending_minus = None
            current_lines.append(line)
            # Extract path: strip 'b/' prefix from '+++ b/path'
            raw = line[4:].strip()
            if raw.startswith("b/"):
                raw = raw[2:]
            elif raw.startswith("a/"):
                raw = raw[2:]
            current_path = raw
            continue
        current_lines.append(line)

    _flush()
    return sections


def count_diff_files(diff_text: str) -> int:
    """Return the number of distinct files touched by a unified diff."""
    paths = _extract_diff_file_paths(diff_text)
    return len(paths)


def _extract_diff_file_paths(diff_text: str) -> set[str]:
    """Return the set of target file paths referenced in a unified diff."""
    paths: set[str] = set()
    for line in (diff_text or "").splitlines():
        if line.startswith("+++ "):
            raw = line[4:].strip()
            if raw.startswith("b/"):
                raw = raw[2:]
            elif raw.startswith("a/"):
                raw = raw[2:]
            if raw and raw != "/dev/null":
                paths.add(raw)
    return paths


def count_diff_changed_lines(diff_text: str) -> int:
    """Count changed lines (+ and -) in a unified diff, excluding headers."""
    count = 0
    for line in (diff_text or "").splitlines():
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith("+") or line.startswith("-"):
            count += 1
    return count


def check_path_traversal(diff_text: str, workspace_root: str = "") -> bool:
    """Return True (safe) when no file path in the diff escapes the workspace.

    Rejects paths that:
    - Are absolute (start with '/' or a Windows drive letter)
    - Contain '..' components after normalisation
    """
    paths = _extract_diff_file_paths(diff_text)
    for raw in paths:
        p = PurePosixPath(raw)
        if p.is_absolute():
            return False
        parts = p.parts
        depth = 0
        for part in parts:
            if part == "..":
                depth -= 1
                if depth < 0:
                    return False
            elif part != ".":
                depth += 1
    return True


def validate_multi_file_diff(
    diff_text: str,
    *,
    workspace_root: str = "",
    max_changed_lines: int | None = None,
    max_files: int | None = None,
) -> tuple[bool, list[str]]:
    """Validate a (potentially multi-file) unified diff.

    Returns (is_valid, list_of_failure_reasons).

    Checks:
    1. Non-empty diff
    2. Valid unified diff format (has at least one +++ header and one @@ hunk)
    3. No path traversal
    4. No binary file indicators
    5. Changed-line count within max_changed_lines (when given)
    6. File count within max_files (when given)
    """
    failures: list[str] = []

    if not diff_text or not diff_text.strip():
        failures.append("empty_diff")
        return False, failures

    # Require at least one +++ header
    if not any(ln.startswith("+++ ") for ln in diff_text.splitlines()):
        failures.append("missing_diff_headers")

    # Require at least one syntactically valid @@ hunk header.
    hunk_lines = [ln for ln in diff_text.splitlines() if ln.startswith("@@")]
    hunk_re = re.compile(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@")
    if not hunk_lines:
        failures.append("missing_diff_hunks")
    elif any(not hunk_re.match(ln) for ln in hunk_lines):
        failures.append("malformed_hunk_header")

    # No binary files
    if "Binary files" in diff_text or "GIT binary patch" in diff_text:
        failures.append("binary_file_in_diff")

    # Path traversal check
    if not check_path_traversal(diff_text, workspace_root):
        failures.append("path_traversal_detected")

    # Changed lines limit
    if max_changed_lines is not None:
        changed = count_diff_changed_lines(diff_text)
        if changed > max_changed_lines:
            failures.append(f"too_many_changed_lines:{changed}>{max_changed_lines}")

    # File count limit
    if max_files is not None:
        n_files = count_diff_files(diff_text)
        if n_files > max_files:
            failures.append(f"too_many_files:{n_files}>{max_files}")

    return len(failures) == 0, failures

