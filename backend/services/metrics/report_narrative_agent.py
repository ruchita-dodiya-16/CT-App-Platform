"""Report Narrative Agent (Phase 3 – Track C2).

Generates a concise 150-word executive summary from structured metric data
using an LLM agent. Falls back to a Jinja2-rendered template on any failure.

Guardrails:
- 500 output token cap
- Structured JSON prompt
- Template-only fallback always available
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

_logger = logging.getLogger(__name__)

_NARRATIVE_TEMPLATE = """AI Engineering Metrics Summary ({period})

During this period the team recorded {total_traces} AI interactions with a total
spend of ${total_cost:.2f}. The AI acceptance rate was {acceptance_rate:.0%} and
{prs_ai_assisted} PRs benefited from AI assistance.

Top waste pattern: {top_waste}. Estimated waste: ${total_waste:.2f}.

{recommendation_text}
""".strip()


def generate_narrative(
    metric_data: Dict[str, Any],
    org_id: Optional[str] = None,
    max_tokens: int = 500,
) -> Dict[str, str]:
    """Generate a 150-word executive summary from metric_data.

    Args:
        metric_data: Dict produced by ``compute_all_metrics`` or the
                     engineering metrics engine.
        org_id: Org identifier forwarded to the LLM SDK runner.
        max_tokens: Output token cap (default 500).

    Returns:
        Dict with keys: narrative (str), source ("ai" | "template").
    """
    template_narrative = _render_template(metric_data)

    try:
        from metrics_intelligence.sdk_runner import run_json_agent

        llm_input = json.dumps(
            {
                "task": "executive_summary",
                "max_words": 150,
                "metric_data": _sanitize_for_llm(metric_data),
            }
        )

        result = run_json_agent(
            agent_key="report_narrative",
            user_message=llm_input,
            org_id=org_id,
            max_tokens=max_tokens,
        )

        narrative = result.get("narrative") or result.get("summary") or ""
        if isinstance(narrative, str) and 30 <= len(narrative.split()) <= 300:
            _logger.info(
                "report_narrative_agent: generated narrative word_count=%d source=ai",
                len(narrative.split()),
            )
            return {"narrative": narrative.strip(), "source": "ai"}

        _logger.warning("report_narrative_agent: LLM output invalid, using template fallback")
    except Exception:
        _logger.warning("report_narrative_agent: LLM failed, using template fallback", exc_info=True)

    return {"narrative": template_narrative, "source": "template"}


def _render_template(metric_data: Dict[str, Any]) -> str:
    """Render the fallback template from metric_data dict."""
    impact = metric_data.get("impact", {})
    acceptance = metric_data.get("acceptance", {})
    waste = metric_data.get("waste", {})

    total_traces = impact.get("total_traces", 0)
    total_cost = metric_data.get("spend", {}).get("total_cost_usd", 0.0)
    acceptance_rate = acceptance.get("ide_acceptance_rate", 0.0)
    prs_ai_assisted = impact.get("prs_ai_assisted", 0)

    patterns = waste.get("patterns", [])
    top_waste = patterns[0].get("pattern_name", "none detected") if patterns else "none detected"
    total_waste = waste.get("total_estimated_waste_usd", 0.0)

    period = metric_data.get("period", "last 30 days")
    recommendation_text = metric_data.get("top_recommendation", "Review AI usage patterns to optimise spend.")

    return _NARRATIVE_TEMPLATE.format(
        period=period,
        total_traces=total_traces,
        total_cost=total_cost,
        acceptance_rate=acceptance_rate,
        prs_ai_assisted=prs_ai_assisted,
        top_waste=top_waste,
        total_waste=total_waste,
        recommendation_text=recommendation_text,
    )


def _sanitize_for_llm(data: Dict[str, Any], max_depth: int = 3) -> Dict[str, Any]:
    """Recursively truncate nested dicts to keep LLM input lean."""
    if max_depth == 0:
        return {}
    result = {}
    for k, v in data.items():
        if isinstance(v, dict):
            result[k] = _sanitize_for_llm(v, max_depth - 1)
        elif isinstance(v, list):
            result[k] = v[:5]
        else:
            result[k] = v
    return result
