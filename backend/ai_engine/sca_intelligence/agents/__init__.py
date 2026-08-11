# SCA v2.5 - Spec §8 Agent shared helpers (envelope post-processing, audit, infra acquisition).
"""Helpers reused across the five SCA AI agents.

Higher-level orchestration (kill / cost / SDK / parse) lives in
``agents/_common.py``; this module owns the small envelope-side primitives
(scrub + validate, allowed-set rendering, untrusted-content fencing, DB/Redis
acquisition, audit-row emission). ``record_invocation`` is intentionally
re-exported here so tests can patch ``ai_engine.sca_intelligence.agents.record_invocation``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any

from sqlalchemy.orm import Session

from ai_engine.sca_intelligence._metrics import emit_metric
from ai_engine.sca_intelligence.audit import record_invocation
from ai_engine.sca_intelligence.envelope import LLMAugmentation, build_allowed_set, validate_envelope
from ai_engine.sca_intelligence.flags import kill_switch_active, layer_enabled
from ai_engine.sca_intelligence.free_text_redaction import redact_secrets_free_text
from ai_engine.sca_intelligence.hallucination_scrubber import scrub
from services.sca.models import VerifyDependenciesResult

logger = logging.getLogger("sca_ai.agents")


def _kill_switch() -> bool:
    """Backward-compatible wrapper; delegates to :mod:`ai_engine.sca_intelligence.flags`."""
    return kill_switch_active()


def _layer_enabled(env: str) -> bool:
    """Backward-compatible wrapper; delegates to :mod:`ai_engine.sca_intelligence.flags`."""
    return layer_enabled(env)


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()


def _json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, default=str)


def fence_untrusted_user_payload(payload: str) -> str:
    """Wrap attacker-controlled text; strip delimiter tags to avoid fence-breakout."""
    safe = (payload or "").replace("</UNTRUSTED_CONTENT>", "").replace("<UNTRUSTED_CONTENT>", "")
    safe = redact_secrets_free_text(safe)
    return f"<UNTRUSTED_CONTENT>\n{safe}\n</UNTRUSTED_CONTENT>"


def _allowed_set_json(result: VerifyDependenciesResult) -> str:
    packages, advisories = build_allowed_set(result)
    return _json(
        {
            "packages": [{"ecosystem": ecosystem, "name": name} for ecosystem, name in sorted(packages)],
            "advisories": sorted(advisories),
        }
    )


def _scrub_and_validate(envelope: LLMAugmentation, result: VerifyDependenciesResult) -> LLMAugmentation | None:
    validate_envelope(envelope, result)
    packages, advisories = build_allowed_set(result)
    names = {name for _, name in packages} | {f"{ecosystem}:{name}" for ecosystem, name in packages}
    scrubbed = scrub(envelope.text, allowed_advisory_ids=advisories, allowed_package_names=names)
    if scrubbed.drop:
        return None
    return envelope.model_copy(update={"text": scrubbed.text, "redaction_applied": scrubbed.redaction_applied})


def _acquire_db(db: Session | None) -> tuple[Session | None, bool]:
    if db is not None:
        return db, False
    try:
        from database.db import SessionLocal

        return SessionLocal(), True
    except Exception as exc:
        logger.warning("sca_ai.db_unavailable error_class=%s", exc.__class__.__name__)
        return None, False


def _close_db(db: Session | None, should_close: bool) -> None:
    if db is not None and should_close:
        db.close()


def _get_redis_client(redis_client: Any | None) -> Any | None:
    if redis_client is not None:
        return redis_client
    try:
        from services.redis_client import get_redis

        return get_redis()
    except Exception as exc:
        logger.warning("sca_ai.redis_unavailable error_class=%s", exc.__class__.__name__)
        emit_metric("sca_ai_cost_governor_unavailable_total")
        return None


def _record_agent_invocation(
    *,
    db: Session | None,
    org_id: int,
    run_id: str | None,
    agent: str,
    prompt_version: str,
    model_id: str,
    input_text: str,
    output_text: str,
    provenance: dict,
    cost_tokens: int,
    started: float,
    redaction_applied: bool,
    outcome: str,
) -> None:
    emit_metric("sca_ai_invocations_total", labels={"agent": agent, "model": model_id, "outcome": outcome})
    emit_metric("sca_ai_latency_ms", int((time.perf_counter() - started) * 1000), labels={"agent": agent})
    if db is None:
        return
    record_invocation(
        db,
        org_id=org_id,
        run_id=run_id,
        agent=agent,
        prompt_version=prompt_version,
        model_id=model_id,
        input_hash=_hash_text(input_text),
        output_hash=_hash_text(output_text),
        provenance=provenance,
        cost_tokens=cost_tokens,
        latency_ms=int((time.perf_counter() - started) * 1000),
        redaction_applied=redaction_applied,
        outcome=outcome,
    )
