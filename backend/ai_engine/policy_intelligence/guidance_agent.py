"""
GuidanceAgent runner (Phase 4). LLM selects/copies relevant rules and emits guidance lines.
"""

from __future__ import annotations

import json
from typing import Any

from policy_intelligence.agent_json import run_json_agent


def run_guidance_agent(
    *,
    intent: str,
    risk_areas: list[str],
    org_rules: list[dict[str, Any]],
    project_rules: list[dict[str, Any]],
    cwd: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Returns parsed JSON with relevant_rules and guidance keys."""
    payload = {
        "intent": intent,
        "risk_areas": risk_areas,
        "org_rules": org_rules[:200],
        "project_rules": project_rules[:200],
    }
    user_message = json.dumps(payload, ensure_ascii=False)
    return run_json_agent(
        agent_key="guidance_agent",
        user_message=user_message,
        cwd=cwd,
        model=model,
    )
