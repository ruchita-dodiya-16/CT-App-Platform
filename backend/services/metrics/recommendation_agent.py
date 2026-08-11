"""Smart Recommendation Engine (Phase 3 – Track C3).

Generates 1-sentence actionable recommendations per waste pattern using LLM.
Caps LLM calls at 8 per scan and falls back to rule-based recommendations.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

_logger = logging.getLogger(__name__)

MAX_LLM_CALLS = 8

# Rule-based fallback recommendations keyed by waste pattern name
_RULE_BASED: Dict[str, str] = {
    "context_overload": "Break large tasks into smaller, focused sessions to reduce context window pressure and improve response quality.",
    "retry_storm": "Review prompts that trigger repeated retries — consider adding more specific instructions or breaking them into sub-tasks.",
    "idle_session": "Close idle AI sessions promptly; long idle times waste tokens on context retention without productivity benefit.",
    "low_acceptance": "Review AI suggestions before accepting — a low acceptance rate may indicate mismatch between prompt style and codebase conventions.",
    "expensive_model_overuse": "Route routine tasks to cheaper models (e.g. Haiku/mini) and reserve premium models for complex reasoning.",
    "background_agent_sprawl": "Audit background agent tasks; parallelised agents with overlapping scopes generate redundant tokens.",
    "redundant_file_edits": "Consolidate file edits within a single session rather than re-opening the same files across sessions.",
    "late_stage_context": "Provide architecture context earlier in the session to avoid costly mid-session clarification traces.",
}


def generate_recommendations(
    waste_patterns: List[Dict[str, Any]],
    org_id: Optional[str] = None,
) -> List[Dict[str, str]]:
    """Generate 1-sentence recommendations for a list of waste patterns.

    Up to MAX_LLM_CALLS patterns get LLM-enriched recommendations;
    the rest receive rule-based fallbacks.

    Args:
        waste_patterns: List of waste pattern dicts (from waste_detection).
        org_id: Org identifier forwarded to the LLM SDK runner.

    Returns:
        List of dicts: [{pattern_name, recommendation, source}, ...]
    """
    recommendations = []
    llm_calls_used = 0

    for pattern in waste_patterns:
        pattern_name = pattern.get("pattern_name", "unknown")
        severity = pattern.get("severity", "low")
        estimated_waste = pattern.get("estimated_waste_usd", 0.0)

        # Rule-based fallback always available
        rule_rec = _RULE_BASED.get(pattern_name, _generic_recommendation(pattern_name))

        if llm_calls_used < MAX_LLM_CALLS and severity in {"high", "critical"}:
            try:
                from metrics_intelligence.sdk_runner import run_json_agent

                llm_input = json.dumps(
                    {
                        "task": "one_sentence_recommendation",
                        "pattern_name": pattern_name,
                        "severity": severity,
                        "estimated_waste_usd": estimated_waste,
                        "details": pattern.get("details", {}),
                    }
                )

                result = run_json_agent(
                    agent_key="recommendation_engine",
                    user_message=llm_input,
                    org_id=org_id,
                    max_tokens=100,
                )

                rec_text = result.get("recommendation") or result.get("text") or ""
                word_count = len(rec_text.split())
                if isinstance(rec_text, str) and 5 <= word_count <= 50:
                    recommendations.append(
                        {
                            "pattern_name": pattern_name,
                            "recommendation": rec_text.strip(),
                            "source": "ai",
                        }
                    )
                    llm_calls_used += 1
                    continue

            except Exception:
                _logger.debug(
                    "recommendation_agent: LLM failed for pattern=%s, using rule-based",
                    pattern_name,
                    exc_info=True,
                )

        recommendations.append(
            {
                "pattern_name": pattern_name,
                "recommendation": rule_rec,
                "source": "rule_based",
            }
        )

    _logger.info(
        "recommendation_agent: patterns=%d llm_calls=%d rule_based=%d",
        len(waste_patterns),
        llm_calls_used,
        len(recommendations) - llm_calls_used,
    )
    return recommendations


def _generic_recommendation(pattern_name: str) -> str:
    return (
        f"Review the '{pattern_name}' waste pattern and adjust AI usage "
        "workflows to reduce unnecessary token consumption."
    )
