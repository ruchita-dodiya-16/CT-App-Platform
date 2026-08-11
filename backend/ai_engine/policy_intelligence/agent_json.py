"""
Helpers for policy intelligence agents that must return JSON.
"""

from __future__ import annotations

import json
from typing import Any

from policy_intelligence.json_extract import parse_json_object
from policy_intelligence.sdk_runner import PolicyAgentKey, run_policy_intelligence_agent


def run_json_agent(
    *,
    agent_key: PolicyAgentKey,
    user_message: str,
    cwd: str | None = None,
    model: str | None = None,
    org_id: str | None = None,
) -> dict[str, Any]:
    text = run_policy_intelligence_agent(
        agent_key=agent_key,
        user_message=user_message,
        cwd=cwd,
        model=model,
        org_id=org_id,
    )
    try:
        return parse_json_object(text)
    except (ValueError, json.JSONDecodeError):
        retry_message = (
            "Your previous response was not valid JSON. "
            "Return ONLY one JSON object with no markdown fences or prose.\n\n"
            f"{user_message}"
        )
        retry_text = run_policy_intelligence_agent(
            agent_key=agent_key,
            user_message=retry_message,
            cwd=cwd,
            model=model,
            org_id=org_id,
        )
        return parse_json_object(retry_text)
