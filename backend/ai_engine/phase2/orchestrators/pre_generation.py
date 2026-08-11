"""
Pre-generation orchestrator — the single entry point for the pre-hook flow.

Flow: hook payload → normalize → intent extraction → rule loading →
file-aware filtering → guidance generation → GuidanceResponse.

Usage::

    from phase2.orchestrators.pre_generation import run_pre_generation

    response = run_pre_generation({
        "user_prompt": "Add JWT auth to the login endpoint",
        "org_id": "org_123",
        "project_id": "proj_456",
        "files": [{"path": "src/auth.py"}],
    })
"""

from __future__ import annotations

import logging
from typing import Any

from phase2.agents.guidance_agent import generate_guidance
from phase2.agents.intent_analyzer import extract_intent
from phase2.hooks.input_processor import process_pre_hook
from phase2.schemas.guidance import GuidanceResponse
from phase2.schemas.hook_payloads import PreHookPayload

logger = logging.getLogger(__name__)


def run_pre_generation(
    payload: dict[str, Any] | PreHookPayload,
    *,
    cwd: str | None = None,
    model: str | None = None,
    use_llm_guidance: bool = True,
) -> GuidanceResponse:
    """Run the full pre-generation guidance pipeline.

    Accepts either a raw dict (from HTTP/JSON) or a ``PreHookPayload``.
    Returns a ``GuidanceResponse`` that is safe to serialize and send to
    an IDE — errors are captured, not raised.
    """
    errors: list[str] = []

    if isinstance(payload, dict):
        hook = process_pre_hook(payload)
    else:
        hook = payload

    if not hook.org_id:
        errors.append("org_id is required")
    if not hook.project_id:
        errors.append("project_id is required")
    if not hook.user_prompt:
        return GuidanceResponse(
            intent="",
            relevant_rules=[],
            guidance=[],
            rule_count=0,
            errors=errors or ["Empty prompt"],
        )

    intent, intent_errors = extract_intent(hook.user_prompt, cwd=cwd, model=model)
    errors.extend(intent_errors)

    guidance_payload, guidance_errors = generate_guidance(
        intent,
        hook.org_id,
        hook.project_id,
        file_paths=hook.file_paths,
        cwd=cwd,
        model=model,
        use_llm_guidance=use_llm_guidance,
    )
    errors.extend(guidance_errors)

    return GuidanceResponse(
        intent=guidance_payload.intent,
        relevant_rules=guidance_payload.relevant_rules,
        guidance=guidance_payload.guidance,
        rule_count=len(guidance_payload.relevant_rules),
        errors=errors,
    )
