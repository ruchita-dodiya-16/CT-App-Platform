"""
Guidance orchestration: hook → intent → rules → guidance payload (Phase 4).
"""

from __future__ import annotations

from typing import Any

from policy_intelligence.guidance_agent import run_guidance_agent
from policy_intelligence.hook_input_processor import HookRequest, process_hook_input
from policy_intelligence.intent_analyzer_agent import run_intent_analyzer_agent
from policy_intelligence.rule_selector import select_relevant_rules
from policy_intelligence.rules_schema import GuidancePayload
from policy_intelligence.workspace_manager import org_rules_path, project_rules_path
from policy_intelligence.yaml_store import load_rules


def build_guidance_payload(
    hook: HookRequest | dict,
    *,
    cwd: str | None = None,
    model: str | None = None,
    use_llm_guidance: bool = True,
) -> GuidancePayload:
    """
    Full pipeline: normalize hook, extract intent, load YAML rules, optional LLM guidance.

    When ``use_llm_guidance`` is False, returns selector-only relevant_rules and empty guidance.
    """
    if isinstance(hook, dict):
        hook = process_hook_input(
            hook.get("user_prompt", ""),
            hook.get("org_id", ""),
            hook.get("project_id", ""),
            hook.get("metadata"),
        )
    intent_out = run_intent_analyzer_agent(hook.user_prompt, cwd=cwd, model=model)
    org_path = org_rules_path(hook.org_id)
    proj_path = project_rules_path(hook.org_id, hook.project_id)
    org_rules = load_rules(org_path) if org_path.is_file() else []
    proj_rules = load_rules(proj_path) if proj_path.is_file() else []
    selected = select_relevant_rules(intent_out, org_rules, proj_rules)
    org_dicts = [r.to_dict() for r in org_rules]
    proj_dicts = [r.to_dict() for r in proj_rules]
    if not use_llm_guidance:
        rel = [r.to_dict() for r in selected]
        return GuidancePayload(
            intent=intent_out.intent,
            relevant_rules=rel,
            guidance=[],
        )
    raw = run_guidance_agent(
        intent=intent_out.intent,
        risk_areas=intent_out.risk_areas,
        org_rules=org_dicts,
        project_rules=proj_dicts,
        cwd=cwd,
        model=model,
    )
    rel = raw.get("relevant_rules") or [r.to_dict() for r in selected]
    if not isinstance(rel, list):
        rel = [r.to_dict() for r in selected]
    g = raw.get("guidance") or []
    if not isinstance(g, list):
        g = []
    guidance_lines = [str(x).strip() for x in g if str(x).strip()]
    return GuidancePayload(
        intent=intent_out.intent,
        relevant_rules=rel,
        guidance=guidance_lines,
    )


def build_guidance_payload_from_prompt(
    user_prompt: str,
    org_id: str,
    project_id: str,
    **kwargs: Any,
) -> GuidancePayload:
    hook = process_hook_input(user_prompt, org_id, project_id)
    return build_guidance_payload(hook, **kwargs)
