from __future__ import annotations

import re

from project_analysis.Auto.finding_utils import primary_location_lines


def run_patch_safety_validation(diff: str, finding: dict) -> bool:
    if not diff.strip():
        return False
    removed_lines = 0
    changed_old_lines: list[int] = []
    current_old_line = 0

    for line in diff.splitlines():
        if line.startswith("@@"):
            match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            if not match:
                return False
            current_old_line = int(match.group(1))
            continue
        if line.startswith(("---", "+++")):
            continue
        if line.startswith("-") and not line.startswith("---"):
            removed_lines += 1
            changed_old_lines.append(current_old_line)
            current_old_line += 1
            continue
        if line.startswith("+") and not line.startswith("+++"):
            changed_old_lines.append(current_old_line)
            continue
        if line.startswith(" "):
            current_old_line += 1

    if removed_lines > 25:
        return False

    start, end = _finding_line_window(finding)
    if start == 0 and end == 0:
        return True
    allowed_start = max(1, start - 80)
    allowed_end = end + 80
    outside = [line_no for line_no in changed_old_lines if line_no < allowed_start or line_no > allowed_end]
    if outside:
        return False
    return True


def _finding_line_window(finding: dict) -> tuple[int, int]:
    parsed = primary_location_lines(finding)
    if parsed is None:
        return (0, 0)
    return parsed
