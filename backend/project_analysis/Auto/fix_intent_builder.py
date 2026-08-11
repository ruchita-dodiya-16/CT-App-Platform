"""Build FixIntent from FixPlan and primary file location (no code generation)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from project_analysis.Auto.finding_utils import primary_location_lines
from project_analysis.Auto.v2_models import (
    DEFAULT_CONSTRAINTS,
    DEFAULT_INVARIANTS,
    FixIntent,
    FixIntentAction,
    FixPlan,
    FixStrategy,
)


def build_fix_intent(
    plan: FixPlan,
    finding: dict[str, Any],
    source_file: Path | None,
) -> FixIntent:
    action = _strategy_to_action(plan.strategy, finding)
    target = _intent_target(plan, finding)
    location = _intent_location(finding, source_file)
    extra_inv: list[str] = list(DEFAULT_INVARIANTS)
    if plan.strategy == FixStrategy.ADD_AUTH_GUARD:
        extra_inv.append("authorization checks must align with existing roles")
    return FixIntent(
        action=action,
        target=target,
        location=location,
        constraints=DEFAULT_CONSTRAINTS,
        invariants=tuple(extra_inv),
    )


def _strategy_to_action(strategy: FixStrategy, finding: dict[str, Any]) -> FixIntentAction:
    title = str(finding.get("title", "")).lower()
    categories = [str(c).lower() for c in (finding.get("categories") or [])]

    if strategy == FixStrategy.CONFIG_EXTERNALIZATION:
        return FixIntentAction.MOVE_TO_ENV
    if strategy == FixStrategy.HARDEN_CONFIG:
        if "cors" in title or any("cors" in c for c in categories):
            return FixIntentAction.RESTRICT_CORS
        return FixIntentAction.HARDEN_SESSION_STORAGE
    if strategy == FixStrategy.ADD_AUTH_GUARD:
        return FixIntentAction.ADD_AUTH_CHECK
    if strategy == FixStrategy.ADD_OWNERSHIP_CHECK:
        return FixIntentAction.ADD_OWNERSHIP_CHECK
    if strategy == FixStrategy.SANITIZE_INPUT:
        return FixIntentAction.SANITIZE_INPUT
    if strategy == FixStrategy.ENCODE_OUTPUT:
        return FixIntentAction.ENCODE_OUTPUT
    if strategy == FixStrategy.ADD_RATE_LIMIT:
        return FixIntentAction.ADD_RATE_LIMIT
    if strategy == FixStrategy.ADD_VALIDATION:
        if "csrf" in title:
            return FixIntentAction.ADD_VALIDATION
        return FixIntentAction.VALIDATE_RANGE
    if strategy == FixStrategy.ENFORCE_HTTPS:
        return FixIntentAction.ENFORCE_HTTPS
    if strategy == FixStrategy.ADD_AUDIT_LOG:
        return FixIntentAction.ADD_AUDIT_LOG
    if strategy == FixStrategy.BREAK_DATA_FLOW:
        return FixIntentAction.BREAK_DATA_FLOW
    return FixIntentAction.GENERIC_MINIMAL_FIX


def _intent_target(plan: FixPlan, finding: dict[str, Any]) -> str:
    hint = str(finding.get("title", "")).strip()
    if hint:
        return hint[:200]
    return plan.strategy.value


def _locations_match_resolved_file(finding: dict[str, Any], source_file: Path) -> bool:
    """If threat-model location file disagrees with resolved path, do not trust line numbers."""
    locs = finding.get("locations") or []
    if not locs or not isinstance(locs[0], dict):
        return False
    hint = str(locs[0].get("file", "") or "").strip()
    if not hint:
        return False
    hint_norm = hint.replace("\\", "/").lower()
    resolved = source_file.resolve()
    res_norm = resolved.as_posix().lower()
    name = resolved.name.lower()
    if name and name in hint_norm:
        return True
    if hint_norm.endswith(res_norm[-min(len(hint_norm), len(res_norm)) :]):
        return True
    return False


def _evidence_line_range(content: str, evidence: Any) -> tuple[int, int] | None:
    ev = str(evidence or "").strip()
    if len(ev) < 4:
        return None
    lines_list = content.splitlines()
    for i, line in enumerate(lines_list, start=1):
        if ev in line:
            return (i, i)
    # substring match without full line
    flat = "\n".join(lines_list)
    if ev in flat:
        idx = flat.index(ev)
        prefix = flat[:idx]
        line_no = prefix.count("\n") + 1
        return (line_no, line_no)
    return None


def _intent_location(finding: dict[str, Any], source_file: Path | None) -> dict[str, Any]:
    file_length = 0
    resolved: Path | None = None
    file_readable = False
    content = ""
    if source_file is not None:
        try:
            resolved = source_file.resolve()
            if resolved.is_file():
                content = resolved.read_text(encoding="utf-8")
                file_length = max(1, len(content.splitlines()))
                file_readable = True
        except OSError:
            resolved = None
            file_readable = False

    lines = primary_location_lines(finding)
    trust_locations = bool(file_readable and resolved and _locations_match_resolved_file(finding, resolved))

    bounds_validation_error: str | None = None
    start_line = 1
    end_line = 1

    if trust_locations and lines is not None:
        start_line, end_line = lines
    elif file_readable and content:
        ev_range = _evidence_line_range(content, finding.get("evidence"))
        if ev_range:
            start_line, end_line = ev_range
        else:
            start_line, end_line = 1, 1
    else:
        start_line, end_line = 1, 1

    # Raw invalid detection when we trusted reported ranges from the finding
    if trust_locations and lines is not None and file_length > 0:
        raw_end = lines[1]
        raw_start = lines[0]
        if raw_end > file_length or raw_start > file_length:
            bounds_validation_error = f"reported range {raw_start}-{raw_end} exceeds file length {file_length}"

    start_line = max(1, int(start_line))
    end_line = max(start_line, int(end_line))
    if file_length > 0:
        end_line = min(file_length, end_line)
        start_line = min(start_line, end_line)

    bounds_valid = bounds_validation_error is None and (
        file_length == 0 or (start_line <= file_length and end_line <= file_length)
    )
    if bounds_validation_error:
        bounds_valid = False

    file_str = ""
    locs = finding.get("locations") or []
    if locs and isinstance(locs[0], dict):
        file_str = str(locs[0].get("file", "") or "").strip()
    if resolved is not None:
        file_str = resolved.as_posix()

    return {
        "file": file_str,
        "start_line": start_line,
        "end_line": end_line,
        "bounds_valid": bounds_valid,
        "bounds_validation_error": bounds_validation_error,
        "locations_trusted": trust_locations,
        "file_length": file_length,
        "intent_bounds": "pass" if bounds_valid else "fail",
    }
