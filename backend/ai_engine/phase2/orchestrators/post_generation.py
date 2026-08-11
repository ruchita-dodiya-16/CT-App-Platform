"""
Post-generation orchestrator — the single entry point for the post-hook flow.

Flow: hook payload → normalize → diff parsing → rule loading →
file-aware filtering → validation agent → ValidationResponse.

Usage::

    from phase2.orchestrators.post_generation import run_post_generation

    response = run_post_generation({
        "diff": "diff --git a/src/auth.py ...",
        "org_id": "org_123",
        "project_id": "proj_456",
    })
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any

from phase2.agents.rule_validator_agent import validate_against_rules
from phase2.hooks.diff_normalizer import normalize_diff
from phase2.hooks.input_processor import process_post_hook
from phase2.schemas.hook_payloads import PostHookPayload
from phase2.schemas.validation import ValidationResponse

logger = logging.getLogger(__name__)


def run_post_generation(
    payload: dict[str, Any] | PostHookPayload,
    *,
    cwd: str | None = None,
    model: str | None = None,
) -> ValidationResponse:
    """Run the full post-generation validation pipeline.

    Accepts either a raw dict (from HTTP/JSON) or a ``PostHookPayload``.
    Returns a ``ValidationResponse`` that is safe to serialize and send
    to an IDE — errors are captured, not raised.
    """
    errors: list[str] = []

    if isinstance(payload, dict):
        hook = process_post_hook(payload)
    else:
        hook = payload

    if not hook.org_id:
        errors.append("org_id is required")
    if not hook.project_id:
        errors.append("project_id is required")
    if not hook.diff:
        return ValidationResponse(
            follows_rules=True,
            violations=[],
            suggestions=[],
            files_analyzed=[],
            rule_count=0,
            errors=errors or ["Empty diff"],
        )

    diff = normalize_diff(hook.diff)

    file_paths = diff.file_paths
    if hook.file_paths and not file_paths:
        file_paths = hook.file_paths

    validation_output, validation_errors = validate_against_rules(
        diff,
        hook.org_id,
        hook.project_id,
        intent_hint=hook.intent_hint,
        cwd=cwd,
        model=model,
    )
    errors.extend(validation_errors)

    violations_dicts = [asdict(v) for v in validation_output.violations]
    suggestions_dicts = [asdict(s) for s in validation_output.suggestions]

    return ValidationResponse(
        follows_rules=validation_output.follows_rules,
        violations=violations_dicts,
        suggestions=suggestions_dicts,
        files_analyzed=file_paths,
        rule_count=0,
        errors=errors,
    )
