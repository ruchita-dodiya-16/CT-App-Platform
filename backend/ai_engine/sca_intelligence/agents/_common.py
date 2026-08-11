# SCA v2.5 - Spec §8 Shared agent runner (deduplicates kill/cost/SDK/parse/audit boilerplate).
"""High-level helpers that all five agents share.

The runner consolidates the common path: kill-switch / per-layer flag, cost
governor, SDK call with one repair retry, JSON parse, envelope provenance
validation, hallucination scrubbing, and audit-row emission. Each agent is
reduced to building inputs, picking a parse target type, and (optionally)
post-processing the validated envelope into its public return shape.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy.orm import Session

from ai_engine.sca_intelligence._metrics import emit_metric
from ai_engine.sca_intelligence.agent_definitions import sca_ai_trusted_system_instructions
from ai_engine.sca_intelligence.cost_governor import CostGovernor
from ai_engine.sca_intelligence.envelope import EnvelopeRejection, LLMAugmentation
from ai_engine.sca_intelligence.flags import layer_enabled
from services.sca.models import VerifyDependenciesResult

T = TypeVar("T", bound=BaseModel)
SdkCallable = Callable[..., Awaitable[str]]

_logger = logging.getLogger("sca_ai.agents.common")

# Use a provider-agnostic model alias. Business logic must never hardcode
# a provider model name — the active LLM profile resolves the alias.
_DEFAULT_MODEL_ALIAS = "agent_fast"
_DAILY_BUDGET_ENV = "SCA_AI_DAILY_TOKEN_BUDGET_PER_ORG"
_DEFAULT_DAILY_BUDGET = "200000"
_REPAIR_RETRY_SUFFIX = "\nRETURN VALID JSON ONLY."


def resolve_model_id(model: str | None) -> str:
    """Return the model alias to use for SCA agent calls.

    Priority: caller-supplied model > SCA_AI_SDK_MODEL env var > default alias.
    The active LLM profile maps the alias to the concrete provider model via LiteLLM.
    """
    return model or os.getenv("SCA_AI_SDK_MODEL", _DEFAULT_MODEL_ALIAS)


@dataclass
class AgentCallContext:
    """Per-call invariants needed for audit + observability emission."""

    agent_key: str
    prompt_version: str
    org_id: int
    run_id: str | None
    model_id: str
    input_text: str
    started: float = field(default_factory=time.perf_counter)


def _record(
    ctx: AgentCallContext,
    *,
    db: Session | None,
    output_text: str,
    provenance: dict | None,
    redaction_applied: bool,
    outcome: str,
) -> None:
    """Lazy-imported audit dispatcher.

    Resolves ``_record_agent_invocation`` from the ``agents`` package namespace
    at call time so tests that patch ``ai_engine.sca_intelligence.agents.record_invocation``
    continue to take effect.
    """
    from ai_engine.sca_intelligence.agents import _record_agent_invocation

    _record_agent_invocation(
        db=db,
        org_id=ctx.org_id,
        run_id=ctx.run_id,
        agent=ctx.agent_key,
        prompt_version=ctx.prompt_version,
        model_id=ctx.model_id,
        input_text=ctx.input_text,
        output_text=output_text,
        provenance=provenance or {},
        cost_tokens=0,
        started=ctx.started,
        redaction_applied=redaction_applied,
        outcome=outcome,
    )


async def _check_cost_governor(ctx: AgentCallContext, *, redis_client: Any | None) -> bool:
    """Return ``True`` if the call is permitted; ``False`` if the budget is exhausted.

    Falls open (returns ``True``) when no Redis client is available — matching the
    historical behavior of every per-agent cost check.
    """
    if redis_client is None:
        return True
    governor = CostGovernor(
        redis_client,
        daily_budget=int(os.getenv(_DAILY_BUDGET_ENV, _DEFAULT_DAILY_BUDGET)),
    )
    return await governor.check_and_charge(
        org_id=ctx.org_id,
        agent_key=ctx.agent_key,
        est_tokens=max(1, len(ctx.input_text) // 4),
    )


async def _call_sdk_with_repair(
    *,
    sdk_callable: SdkCallable,
    agent_key: str,
    system_prompt: str,
    user_content: str,
    org_id: int,
    model: str | None,
    target_type: type[T],
    mcp_tools: list[Any] | None = None,
) -> tuple[T | None, str]:
    """Run the SDK once; on parse failure, retry once with a stricter instruction.

    ``sdk_callable`` is supplied by the calling agent module (typically its own
    bound ``run_sca_ai_agent_async``) so unit-test patches at the agent module's
    namespace are honored. Returns ``(parsed_or_None, raw_text_of_last_attempt)``.
    """
    raw = await sdk_callable(
        agent_key=agent_key,
        system_prompt=system_prompt,
        user_message=user_content,
        org_id=org_id,
        model=model,
        mcp_tools=mcp_tools,
    )
    try:
        return target_type.model_validate_json(raw), raw
    except Exception:
        pass
    raw = await sdk_callable(
        agent_key=agent_key,
        system_prompt=system_prompt,
        user_message=user_content + _REPAIR_RETRY_SUFFIX,
        org_id=org_id,
        model=model,
        mcp_tools=mcp_tools,
    )
    try:
        return target_type.model_validate_json(raw), raw
    except Exception:
        return None, raw


async def execute_pre_envelope_pipeline(
    ctx: AgentCallContext,
    *,
    flag_env: str,
    target_type: type[T],
    result: VerifyDependenciesResult,
    user_content: str,
    model: str | None,
    db: Session | None,
    redis_client: Any | None,
    sdk_callable: SdkCallable,
    mcp_tools: list[Any] | None = None,
) -> tuple[T | None, str]:
    """Kill → cost → SDK+repair → JSON parse, with audit on every failure.

    Returns ``(parsed_or_None, raw)``. The caller is responsible for any
    post-parse work (envelope provenance, scrubber, success audit).
    """
    from ai_engine.sca_intelligence.agents import _allowed_set_json

    if not layer_enabled(flag_env):
        _record(ctx, db=db, output_text="", provenance=None, redaction_applied=False, outcome="killed")
        return None, ""

    from ai_engine.sca_intelligence.agents import _get_redis_client

    rc = _get_redis_client(redis_client)
    if not await _check_cost_governor(ctx, redis_client=rc):
        emit_metric("sca_ai_cost_governor_blocked_total", labels={"agent": ctx.agent_key})
        _record(ctx, db=db, output_text="", provenance=None, redaction_applied=False, outcome="cost_blocked")
        return None, ""

    system_prompt = sca_ai_trusted_system_instructions(ctx.agent_key, _allowed_set_json(result))
    parsed, raw = await _call_sdk_with_repair(
        sdk_callable=sdk_callable,
        agent_key=ctx.agent_key,
        system_prompt=system_prompt,
        user_content=user_content,
        org_id=ctx.org_id,
        model=model,
        target_type=target_type,
        mcp_tools=mcp_tools,
    )
    if parsed is None:
        emit_metric("sca_ai_envelope_rejected_total", labels={"reason": "schema"})
        _record(ctx, db=db, output_text=raw, provenance=None, redaction_applied=False, outcome="schema_fail")
    return parsed, raw


async def run_augmented_agent(
    ctx: AgentCallContext,
    *,
    flag_env: str,
    result: VerifyDependenciesResult,
    user_content: str,
    model: str | None,
    db: Session | None,
    redis_client: Any | None,
    sdk_callable: SdkCallable,
    finalize: Callable[[LLMAugmentation], tuple[Any, str]] | None = None,
) -> Any | None:
    """Full envelope-emitting pipeline shared by Explainer and PR-Comment agents.

    Pipeline: kill → cost → SDK + JSON repair retry → parse ``LLMAugmentation`` →
    envelope provenance validate → hallucination scrub → audit success → return.

    ``finalize`` may transform the validated envelope into the agent's public
    return value; if provided it must return ``(public_value, output_text_for_audit)``
    so the success audit row records the full surface (e.g. PR-comment markdown
    block) rather than only the envelope text. When ``finalize`` is ``None`` the
    accepted ``LLMAugmentation`` is returned and ``output_text=accepted.text``.
    """
    from ai_engine.sca_intelligence.agents import _scrub_and_validate

    parsed, raw = await execute_pre_envelope_pipeline(
        ctx,
        flag_env=flag_env,
        target_type=LLMAugmentation,
        result=result,
        user_content=user_content,
        model=model,
        db=db,
        redis_client=redis_client,
        sdk_callable=sdk_callable,
    )
    if parsed is None:
        return None

    try:
        accepted = _scrub_and_validate(parsed, result)
    except EnvelopeRejection:
        emit_metric("sca_ai_envelope_rejected_total", labels={"reason": "provenance"})
        _record(
            ctx,
            db=db,
            output_text=raw,
            provenance=parsed.provenance.model_dump(mode="json"),
            redaction_applied=False,
            outcome="provenance_fail",
        )
        return None
    if accepted is None:
        emit_metric("sca_ai_envelope_rejected_total", labels={"reason": "scrubber"})
        _record(
            ctx,
            db=db,
            output_text=raw,
            provenance=parsed.provenance.model_dump(mode="json"),
            redaction_applied=True,
            outcome="scrubber_drop",
        )
        return None

    if finalize is None:
        public_value: Any = accepted
        output_text = accepted.text
    else:
        public_value, output_text = finalize(accepted)
    _record(
        ctx,
        db=db,
        output_text=output_text,
        provenance=accepted.provenance.model_dump(mode="json"),
        redaction_applied=accepted.redaction_applied,
        outcome="success",
    )
    return public_value


def record_success(
    ctx: AgentCallContext,
    *,
    db: Session | None,
    output_text: str,
    provenance: dict,
    redaction_applied: bool,
) -> None:
    """Public success-audit emitter for agents that don't fit ``run_augmented_agent``."""
    _record(
        ctx,
        db=db,
        output_text=output_text,
        provenance=provenance,
        redaction_applied=redaction_applied,
        outcome="success",
    )
