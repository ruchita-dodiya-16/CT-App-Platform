"""
ValidationAgent runner (Phase 5) — diff/code vs rules.
"""

from __future__ import annotations

import json
from typing import Any

from policy_intelligence.agent_json import run_json_agent


def run_validation_agent(
    *,
    rules_context: list[dict[str, Any]],
    code_or_diff: str,
    cwd: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    payload = {
        "rules_context": rules_context[:300],
        "code_or_diff": code_or_diff[:200_000],
    }
    user_message = json.dumps(payload, ensure_ascii=False)
    return run_json_agent(
        agent_key="validation_agent",
        user_message=user_message,
        cwd=cwd,
        model=model,
    )
