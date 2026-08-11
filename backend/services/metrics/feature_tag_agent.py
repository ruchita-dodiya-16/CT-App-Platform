"""
AI-powered feature tag enrichment and session work classification.

Calls LLM agents from ``ai_engine/metrics_intelligence/``:
  - SessionWorkClassifierAgent  → work_category, work_summary, effectiveness_score
  - FeatureTagEnricherAgent     → feature_tags, initiative, tag_source

Called asynchronously from Celery tasks after session finalization.
Falls back to deterministic ``classify_work_type()`` on any LLM failure.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from services.metrics.feature_tagger import classify_work_type

_logger = logging.getLogger(__name__)


def enrich_session_work_classification(
    *,
    conversation_id: str,
    branch_name: Optional[str] = None,
    dominant_intent: Optional[str] = None,
    prompt_intents: Optional[list[str]] = None,
    file_paths: Optional[list[str]] = None,
    tool_names: Optional[list[str]] = None,
    total_traces: int = 0,
    total_tool_calls: int = 0,
    total_file_edits: int = 0,
    context_compactions: int = 0,
    session_duration_ms: Optional[int] = None,
    composer_mode: Optional[str] = None,
    retry_count: int = 0,
    stop_status: Optional[str] = None,
    org_id: Optional[str] = None,
) -> dict[str, Any]:
    """
    Classify session work via SessionWorkClassifierAgent (LLM).

    Returns dict with: work_category, work_summary, effectiveness_score, source
    """
    deterministic_category = classify_work_type(
        prompt_intents=prompt_intents,
        file_paths=file_paths,
        branch_name=branch_name,
        tool_names=tool_names,
    )

    try:
        from metrics_intelligence.sdk_runner import run_json_agent

        llm_input = json.dumps(
            {
                "conversation_id": conversation_id,
                "branch_name": branch_name,
                "dominant_intent": dominant_intent,
                "prompt_intents": (prompt_intents or [])[:50],
                "file_paths": (file_paths or [])[:100],
                "tool_names": (tool_names or [])[:50],
                "total_traces": total_traces,
                "total_tool_calls": total_tool_calls,
                "total_file_edits": total_file_edits,
                "context_compactions": context_compactions,
                "session_duration_ms": session_duration_ms,
                "composer_mode": composer_mode,
                "retry_count": retry_count,
                "stop_status": stop_status,
            }
        )

        result = run_json_agent(
            agent_key="session_work_classifier",
            user_message=llm_input,
            org_id=org_id,
        )

        valid_categories = {
            "feature",
            "bugfix",
            "refactor",
            "testing",
            "documentation",
            "infra",
            "security",
            "exploration",
            "mixed",
        }

        work_category = result.get("work_category", deterministic_category)
        if work_category not in valid_categories:
            work_category = deterministic_category

        effectiveness = result.get("effectiveness_score")
        if isinstance(effectiveness, (int, float)) and 0 <= effectiveness <= 1:
            effectiveness = round(float(effectiveness), 2)
        else:
            effectiveness = None

        work_summary = result.get("work_summary")
        if isinstance(work_summary, str):
            work_summary = work_summary[:255]
        else:
            work_summary = None

        _logger.info(
            "feature_tag_agent.session_classified conversation_id=%s category=%s "
            "effectiveness=%.2f summary=%r source=ai",
            conversation_id,
            work_category,
            effectiveness or 0.0,
            work_summary,
        )

        return {
            "work_category": work_category,
            "work_summary": work_summary,
            "effectiveness_score": effectiveness,
            "source": "ai",
        }

    except Exception:
        _logger.warning(
            "feature_tag_agent.session_fallback conversation_id=%s using deterministic category=%s",
            conversation_id,
            deterministic_category,
            exc_info=True,
        )
        return {
            "work_category": deterministic_category,
            "work_summary": None,
            "effectiveness_score": None,
            "source": "deterministic_fallback",
        }


def enrich_feature_tags(
    *,
    branch_name: Optional[str] = None,
    file_paths: Optional[list[str]] = None,
    prompt_texts: Optional[list[str]] = None,
    work_summary: Optional[str] = None,
    work_category: Optional[str] = None,
    org_feature_patterns: Optional[list] = None,
    org_id: Optional[str] = None,
    # Phase 3: PR context enrichment
    pr_title: Optional[str] = None,
    pr_description: Optional[str] = None,
    commit_messages: Optional[list[str]] = None,
    files_changed: Optional[list[str]] = None,
) -> dict[str, Any]:
    """
    Extract feature tags via FeatureTagEnricherAgent (LLM).

    Returns dict with: feature_tags, initiative, tag_source, confidence, source
    """
    from services.metrics.feature_tagger import extract as extract_deterministic

    deterministic_tag = extract_deterministic(branch_name, org_feature_patterns)

    try:
        from metrics_intelligence.sdk_runner import run_json_agent

        llm_input = json.dumps(
            {
                "branch_name": branch_name,
                "file_paths": (file_paths or [])[:100],
                "prompt_texts": [(t or "")[:500] for t in (prompt_texts or [])[:20]],
                "work_summary": work_summary,
                "work_category": work_category,
                "org_feature_patterns": [str(p) for p in (org_feature_patterns or [])[:20]]
                if org_feature_patterns
                else [],
                # Phase 3: PR context
                "pr_title": (pr_title or "")[:255],
                "pr_description": (pr_description or "")[:1000],
                "commit_messages": [(m or "")[:255] for m in (commit_messages or [])[:10]],
                "files_changed": (files_changed or [])[:50],
            }
        )

        result = run_json_agent(
            agent_key="feature_tag_enricher",
            user_message=llm_input,
            org_id=org_id,
        )

        feature_tags = result.get("feature_tags", [])
        if not isinstance(feature_tags, list):
            feature_tags = [deterministic_tag] if deterministic_tag else []
        else:
            feature_tags = [str(t)[:255] for t in feature_tags[:10]]

        confidence = result.get("confidence", 0.0)
        if not isinstance(confidence, (int, float)) or not (0 <= confidence <= 1):
            confidence = 0.0

        _logger.info(
            "feature_tag_agent.tags_enriched branch=%s tags=%s initiative=%s confidence=%.2f source=ai",
            branch_name,
            feature_tags,
            result.get("initiative"),
            confidence,
        )

        return {
            "feature_tags": feature_tags,
            "initiative": result.get("initiative"),
            "tag_source": result.get("tag_source", "inferred"),
            "confidence": round(float(confidence), 2),
            "source": "ai",
        }

    except Exception:
        _logger.warning(
            "feature_tag_agent.tags_fallback branch=%s using deterministic tag=%s",
            branch_name,
            deterministic_tag,
            exc_info=True,
        )
        return {
            "feature_tags": [deterministic_tag] if deterministic_tag else [],
            "initiative": None,
            "tag_source": "branch" if deterministic_tag else None,
            "confidence": 0.5 if deterministic_tag else 0.0,
            "source": "deterministic_fallback",
        }
