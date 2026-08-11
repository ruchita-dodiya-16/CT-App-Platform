"""
Async metrics intelligence tasks — AI-powered enrichment via Celery.

These tasks run LLM-backed agents in the background so the hook hot path
is never blocked by LLM latency.  Each task updates the relevant DB row
(AgentTrace or DevSession) with the AI-enriched classification.

Workflow:
  1. PolicyEngine.analyze() saves trace with deterministic classification.
  2. PolicyEngine dispatches ``run_prompt_intent_enrichment.delay(trace_id)``
     for every trace that has prompt text.
  3. On session finalization, PolicyEngine dispatches
     ``run_session_enrichment.delay(session_id, conversation_id)``.

All failures are caught and logged — they never affect hook latency or
backend stability.  The deterministic classification is always preserved
as the baseline.
"""

import logging

from celery_app import celery

logger = logging.getLogger(__name__)


@celery.task(
    name="tasks.metrics_intelligence_tasks.run_prompt_intent_enrichment",
    soft_time_limit=30,
    time_limit=45,
    ignore_result=True,
    queue="low_priority",
)
def run_prompt_intent_enrichment(
    trace_id: int,
    prompt: str,
    tool_name: str | None = None,
    file_path: str | None = None,
    attachments_count: int = 0,
    composer_mode: str | None = None,
    event_type: str | None = None,
    context_tokens: int | None = None,
    branch_name: str | None = None,
    org_id: str | None = None,
):
    """Enrich a single AgentTrace with LLM-classified intent and complexity."""
    try:
        from services.metrics.prompt_classifier import classify_intent_with_ai

        result = classify_intent_with_ai(
            prompt=prompt,
            tool_name=tool_name,
            file_path=file_path,
            attachments_count=attachments_count,
            composer_mode=composer_mode,
            event_type=event_type,
            context_tokens=context_tokens,
            branch_name=branch_name,
            org_id=org_id,
        )

        if result.get("source") == "deterministic":
            return

        _update_trace_intent(
            trace_id=trace_id,
            intent=result["intent"],
            confidence=result["intent_confidence"],
            complexity=result["complexity"],
        )

        logger.info(
            "metrics_intel.prompt_enriched trace_id=%s intent=%s confidence=%.2f complexity=%s source=%s",
            trace_id,
            result["intent"],
            result["intent_confidence"],
            result["complexity"],
            result["source"],
        )

    except Exception:
        logger.exception("metrics_intel.prompt_enrichment_failed trace_id=%s", trace_id)


@celery.task(
    name="tasks.metrics_intelligence_tasks.run_session_enrichment",
    soft_time_limit=60,
    time_limit=90,
    ignore_result=True,
    queue="low_priority",
)
def run_session_enrichment(
    session_id: int,
    conversation_id: str,
    branch_name: str | None = None,
    org_id: str | None = None,
):
    """Enrich a finalized DevSession with LLM work type."""
    try:
        session_signals = _collect_session_signals(session_id, conversation_id)
        if not session_signals:
            return

        from services.metrics.feature_tag_agent import (
            enrich_feature_tags,
            enrich_session_work_classification,
        )

        work_result = enrich_session_work_classification(
            conversation_id=conversation_id,
            branch_name=branch_name,
            dominant_intent=session_signals.get("dominant_intent"),
            prompt_intents=session_signals.get("prompt_intents"),
            file_paths=session_signals.get("file_paths"),
            tool_names=session_signals.get("tool_names"),
            total_traces=session_signals.get("total_traces", 0),
            total_tool_calls=session_signals.get("total_tool_calls", 0),
            total_file_edits=session_signals.get("total_file_edits", 0),
            context_compactions=session_signals.get("context_compactions", 0),
            session_duration_ms=session_signals.get("session_duration_ms"),
            composer_mode=session_signals.get("composer_mode"),
            retry_count=session_signals.get("retry_count", 0),
            stop_status=session_signals.get("stop_status"),
            org_id=org_id,
        )

        tag_result = enrich_feature_tags(
            branch_name=branch_name,
            file_paths=session_signals.get("file_paths"),
            prompt_texts=session_signals.get("prompt_texts"),
            work_summary=work_result.get("work_summary"),
            work_category=work_result.get("work_category"),
            org_feature_patterns=session_signals.get("org_feature_patterns"),
            org_id=org_id,
        )

        _update_session_enrichment(
            session_id=session_id,
            work_category=work_result.get("work_category"),
            work_summary=work_result.get("work_summary"),
            effectiveness_score=work_result.get("effectiveness_score"),
            feature_tags=tag_result.get("feature_tags"),
        )

        tags = tag_result.get("feature_tags")
        _update_trace_feature_tags(
            conversation_id=conversation_id,
            feature_tag=tags[0] if tags else None,
        )

        logger.info(
            "metrics_intel.session_enriched session_id=%s conversation_id=%s "
            "work_category=%s effectiveness=%.2f feature_tags=%s",
            session_id,
            conversation_id,
            work_result.get("work_category"),
            work_result.get("effectiveness_score") or 0.0,
            tag_result.get("feature_tags"),
        )

    except Exception:
        logger.exception(
            "metrics_intel.session_enrichment_failed session_id=%s conversation_id=%s",
            session_id,
            conversation_id,
        )


def _update_trace_intent(
    trace_id: int,
    intent: str,
    confidence: float,
    complexity: str,
) -> None:
    """Update AgentTrace with AI-classified intent (replaces deterministic)."""
    from database.session import get_db

    db = next(get_db())
    try:
        from database.models.governance_models import AgentTrace

        trace = db.query(AgentTrace).filter(AgentTrace.id == trace_id).first()
        if trace:
            trace.prompt_intent = intent
            trace.intent_confidence = confidence
            trace.prompt_complexity = complexity
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _update_session_enrichment(
    session_id: int,
    work_category: str | None,
    work_summary: str | None,
    effectiveness_score: float | None,
    feature_tags: list[str] | None,
) -> None:
    """Update DevSession with AI-classified work data."""
    from database.session import get_db

    db = next(get_db())
    try:
        from database.models.metrics_models import DevSession

        session = db.query(DevSession).filter(DevSession.id == session_id).first()
        if session:
            if work_category:
                session.work_category = work_category
            if work_summary:
                session.work_summary = work_summary[:255]
            if effectiveness_score is not None:
                session.effectiveness_score = effectiveness_score
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _update_trace_feature_tags(
    conversation_id: str,
    feature_tag: str | None,
) -> None:
    """Backfill AI-enriched feature_tag on all traces in a session."""
    if not feature_tag:
        return

    from database.session import get_db

    db = next(get_db())
    try:
        from database.models.governance_models import AgentTrace

        traces = (
            db.query(AgentTrace)
            .filter(
                AgentTrace.conversation_id == conversation_id,
                AgentTrace.feature_tag.is_(None),
            )
            .all()
        )
        for trace in traces:
            trace.feature_tag = feature_tag
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _collect_session_signals(
    session_id: int,
    conversation_id: str,
) -> dict | None:
    """Gather signals from traces + session for LLM."""
    from database.session import get_db

    db = next(get_db())
    try:
        from database.models.governance_models import AgentTrace
        from database.models.metrics_models import DevSession

        session = db.query(DevSession).filter(DevSession.id == session_id).first()
        if not session:
            return None

        traces = (
            db.query(AgentTrace)
            .filter(AgentTrace.conversation_id == conversation_id)
            .order_by(AgentTrace.created_at.asc())
            .limit(200)
            .all()
        )

        prompt_intents = [t.prompt_intent for t in traces if t.prompt_intent]
        prompt_texts = [(t.payload_summary or {}).get("command", "") for t in traces if t.payload_summary]
        file_paths = list(
            {
                (t.payload_summary or {}).get("file_path", "")
                for t in traces
                if t.payload_summary and t.payload_summary.get("file_path")
            }
        )
        tool_names = list({t.event_type for t in traces if t.event_type})

        retry_count = sum(1 for t in traces if t.retry_of_trace_id is not None)

        org_feature_patterns = None
        try:
            from database.models.governance_models import GovernanceConfig

            config = db.query(GovernanceConfig).filter(GovernanceConfig.org_id == session.org_id).first()
            if config and config.feature_tag_patterns:
                org_feature_patterns = config.feature_tag_patterns
        except Exception:
            pass

        return {
            "dominant_intent": session.dominant_intent,
            "prompt_intents": prompt_intents,
            "prompt_texts": [t for t in prompt_texts if t],
            "file_paths": file_paths,
            "tool_names": tool_names,
            "total_traces": len(traces),
            "total_tool_calls": session.total_tool_calls,
            "total_file_edits": session.total_file_edits,
            "context_compactions": session.context_compactions,
            "session_duration_ms": session.session_duration_ms,
            "composer_mode": session.composer_mode,
            "retry_count": retry_count,
            "stop_status": session.end_reason,
            "org_feature_patterns": org_feature_patterns,
        }
    finally:
        db.close()
