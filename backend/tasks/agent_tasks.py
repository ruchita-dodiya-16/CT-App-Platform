"""
Async agent execution tasks — dispatched from governance routes.

These tasks run agent intelligence pipelines in the background via Celery
so that hook responses are never blocked by agent processing time.
All failures are caught and logged — they never affect backend stability.
"""

import logging

from celery_app import celery

logger = logging.getLogger(__name__)


@celery.task(
    name="tasks.agent_tasks.run_post_generation_validation",
    soft_time_limit=60,
    time_limit=90,
    ignore_result=True,
)
def run_post_generation_validation(
    diff_or_code: str,
    org_id: int,
    project_id: int,
    trace_id: str = "",
    intent_hint: str = "",
    file_paths: list | None = None,
):
    """Run post-generation validation asynchronously.

    Called after ``afterFileEdit`` / ``afterAgentResponse`` hooks.
    Results are logged for audit; failures are silently caught.
    """
    try:
        from integrations.agent_runner import run_post_generation_safe

        result = run_post_generation_safe(
            diff_or_code=diff_or_code,
            org_id=org_id,
            project_id=project_id,
            intent_hint=intent_hint,
            file_paths=file_paths,
            timeout=55,
        )

        if result.success:
            data = result.data
            violations = data.get("violations", [])
            logger.info(
                "Post-generation validation complete: trace=%s follows_rules=%s violations=%d elapsed=%dms",
                trace_id,
                data.get("follows_rules", True),
                len(violations),
                result.elapsed_ms,
            )
        else:
            logger.warning(
                "Post-generation validation failed: trace=%s errors=%s",
                trace_id,
                result.errors,
            )

        return result.to_dict()

    except Exception:
        logger.exception("Post-generation validation task crashed: trace=%s", trace_id)
        return {"success": False, "errors": ["Task-level failure"]}


@celery.task(
    name="tasks.agent_tasks.run_pre_generation_guidance",
    soft_time_limit=45,
    time_limit=60,
    ignore_result=False,
)
def run_pre_generation_guidance(
    prompt: str,
    org_id: int,
    project_id: int,
    trace_id: str = "",
    file_paths: list | None = None,
    use_llm_guidance: bool = True,
):
    """Run pre-generation guidance asynchronously.

    Can be used when guidance is computed out-of-band and stored
    for later retrieval (e.g. via polling or SSE).
    """
    try:
        from integrations.agent_runner import run_pre_generation_safe

        result = run_pre_generation_safe(
            prompt=prompt,
            org_id=org_id,
            project_id=project_id,
            file_paths=file_paths,
            use_llm_guidance=use_llm_guidance,
            timeout=40,
        )

        if result.success:
            logger.info(
                "Pre-generation guidance complete: trace=%s has_guidance=%s elapsed=%dms",
                trace_id,
                result.data.get("has_guidance", False),
                result.elapsed_ms,
            )
        else:
            logger.warning(
                "Pre-generation guidance failed: trace=%s errors=%s",
                trace_id,
                result.errors,
            )

        return result.to_dict()

    except Exception:
        logger.exception("Pre-generation guidance task crashed: trace=%s", trace_id)
        return {"success": False, "errors": ["Task-level failure"]}
