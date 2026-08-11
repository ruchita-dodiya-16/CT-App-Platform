"""
Guidance generation — composes Phase 1's ``GuidanceAgent`` with the
``rules_engine.accessor`` for clean rule loading.

Unlike Phase 1's ``guidance_service`` which loads YAML files directly,
this wrapper uses ``get_combined_rules`` from the Phase 1B accessor and
adds file-aware rule filtering.
"""

from __future__ import annotations

import logging

from policy_intelligence.rule_selector import select_relevant_rules
from policy_intelligence.rules_schema import GuidancePayload, IntentOutput

from phase2.utils.rule_matcher import filter_rules_by_files

logger = logging.getLogger(__name__)


def generate_guidance(
    intent: IntentOutput,
    org_id: str,
    project_id: str,
    *,
    file_paths: list[str] | None = None,
    cwd: str | None = None,
    model: str | None = None,
    use_llm_guidance: bool = True,
) -> tuple[GuidancePayload, list[str]]:
    """Generate pre-code guidance from rules + intent.

    Returns ``(GuidancePayload, errors)`` where errors captures rule loading
    or agent failures without raising.

    Uses ``rules_engine.accessor.get_combined_rules`` so callers don't need
    to know about workspace file paths.
    """
    errors: list[str] = []

    try:
        from rules_engine.accessor import get_combined_rules

        rules_response = get_combined_rules(org_id, project_id)
        errors.extend(rules_response.errors)
        all_rules = rules_response.rules
    except Exception as exc:
        logger.warning("Failed to load rules via accessor: %s", exc)
        errors.append(f"Rule loading failed: {exc}")
        all_rules = []

    if file_paths:
        file_filtered = filter_rules_by_files(all_rules, file_paths)
    else:
        file_filtered = all_rules

    selected = select_relevant_rules(
        intent,
        file_filtered,
        [],
        max_rules=25,
        min_score=0.0,
    )

    if not use_llm_guidance or not selected:
        return GuidancePayload(
            intent=intent.intent,
            relevant_rules=[r.to_dict() for r in selected],
            guidance=[],
        ), errors

    try:
        from policy_intelligence.guidance_agent import run_guidance_agent

        org_dicts = [r.to_dict() for r in all_rules]
        raw = run_guidance_agent(
            intent=intent.intent,
            risk_areas=intent.risk_areas,
            org_rules=org_dicts,
            project_rules=[],
            cwd=cwd,
            model=model,
        )
        rel = raw.get("relevant_rules")
        if not isinstance(rel, list):
            rel = [r.to_dict() for r in selected]
        g = raw.get("guidance") or []
        if not isinstance(g, list):
            g = []
        guidance_lines = [str(x).strip() for x in g if str(x).strip()]

        return GuidancePayload(
            intent=intent.intent,
            relevant_rules=rel,
            guidance=guidance_lines,
        ), errors

    except Exception as exc:
        logger.warning("Guidance agent failed: %s", exc)
        errors.append(f"Guidance agent failed: {exc}")
        return GuidancePayload(
            intent=intent.intent,
            relevant_rules=[r.to_dict() for r in selected],
            guidance=[g for r in selected for g in r.guidance[:2]],
        ), errors
