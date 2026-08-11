from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Mapping
from typing import Any

import asyncpg
from brain_assembler.pii import get_redactor
from fastapi import HTTPException
from opentelemetry import trace

from brain_api.config import PRSFlags, get_settings, prs_flags
from brain_api.governance.audit import audit_writer
from brain_api.logging_config import get_logger
from brain_api.metrics import (
    BRAIN_PRS_USAGE_EVENTS_FAILED_TOTAL,
    BRAIN_PRS_USAGE_EVENTS_TOTAL,
    BRAIN_PRS_USAGE_OBSERVE_LATENCY_MS,
    BRAIN_PRS_USAGE_OBSERVE_TOTAL,
)

_log = get_logger("brain.prs.internal.usage_observer", internal=True)
_tracer = trace.get_tracer("brain.prs")
_sink_singleton: PRSSignalSink | None = None
_sink_lock = asyncio.Lock()

_INSERT_SQL = """
    INSERT INTO prs_internal_decision_signals (
        org_id,
        change_id,
        snapshot_atom_id,
        surface,
        actor_hash,
        action_taken,
        score_at_decision,
        project_score_at_decision,
        projected_score_if_merged,
        rationale_hash,
        selected_reason_codes,
        selected_action_codes,
        payload_jsonb
    )
    VALUES (
        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, $12::jsonb, $13::jsonb
    )
    ON CONFLICT DO NOTHING
"""


def _json_dumps(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _hash_text(value: str | None) -> str | None:
    if not value:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _classify_insert_failure(exc: Exception) -> str:
    if isinstance(exc, asyncpg.InsufficientPrivilegeError):
        return "role_denied"
    if isinstance(exc, asyncpg.PostgresConnectionError):
        return "db_unreachable"
    if isinstance(exc, asyncio.TimeoutError):
        return "timeout"
    return "db_error"


def _build_signal_row_args(
    *,
    org_id: int,
    change_id: str | None,
    snapshot_atom_id: str | None,
    surface: str,
    actor_hash: str | None,
    action_taken: str,
    score_at_decision: int | None,
    project_score_at_decision: float | None,
    projected_score_if_merged: float | None,
    selected_reason_codes: list[str],
    selected_action_codes: list[str],
    payload: Mapping[str, Any],
) -> tuple[Any, ...]:
    redacted_payload, _ = get_redactor().redact_payload(dict(payload))
    rationale_value = redacted_payload.get("rationale") if isinstance(redacted_payload, dict) else None
    rationale_hash = _hash_text(str(rationale_value)) if rationale_value else None
    payload_jsonb = _json_dumps(redacted_payload if isinstance(redacted_payload, dict) else {})
    return (
        org_id,
        change_id,
        snapshot_atom_id,
        surface,
        actor_hash,
        action_taken,
        score_at_decision,
        project_score_at_decision,
        projected_score_if_merged,
        rationale_hash,
        _json_dumps({"items": selected_reason_codes}),
        _json_dumps({"items": selected_action_codes}),
        payload_jsonb,
    )


class PRSSignalSink:
    def __init__(self, *, flags: PRSFlags) -> None:
        self._flags = flags
        self._pool: asyncpg.Pool | None = None
        self._pool_lock = asyncio.Lock()

    async def _internal_pool(self) -> asyncpg.Pool | None:
        dsn = self._flags.BRAIN_INTERNAL_DB_DSN
        if not dsn:
            return None
        async with self._pool_lock:
            if self._pool is None:
                self._pool = await asyncpg.create_pool(
                    dsn=dsn,
                    min_size=1,
                    max_size=4,
                    command_timeout=5,
                )
        return self._pool

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def observe(
        self,
        *,
        org_id: int,
        change_id: str | None,
        snapshot_atom_id: str | None,
        surface: str,
        actor_hash: str | None,
        action_taken: str,
        score_at_decision: int | None,
        project_score_at_decision: float | None,
        projected_score_if_merged: float | None,
        selected_reason_codes: list[str],
        selected_action_codes: list[str],
        payload: Mapping[str, Any],
    ) -> None:
        if not self._flags.PRS_SIGNAL_SINK_ENABLED:
            return

        started = time.perf_counter()
        accepted = False
        try:
            row_args = _build_signal_row_args(
                org_id=org_id,
                change_id=change_id,
                snapshot_atom_id=snapshot_atom_id,
                surface=surface,
                actor_hash=actor_hash,
                action_taken=action_taken,
                score_at_decision=score_at_decision,
                project_score_at_decision=project_score_at_decision,
                projected_score_if_merged=projected_score_if_merged,
                selected_reason_codes=selected_reason_codes,
                selected_action_codes=selected_action_codes,
                payload=payload,
            )
            with _tracer.start_as_current_span("brain.prs.usage.observe") as span:
                span.set_attribute("org_id", org_id)
                span.set_attribute("surface", surface)
                span.set_attribute("action_taken", action_taken)
                pool = await self._internal_pool()
                if pool is not None:
                    async with pool.acquire() as conn:
                        result = await conn.execute(_INSERT_SQL, *row_args)
                else:
                    aw = await audit_writer()
                    async with aw.pool.acquire() as conn:
                        async with conn.transaction():
                            await conn.execute("SET LOCAL ROLE brain_internal_worker")
                            result = await conn.execute(_INSERT_SQL, *row_args)
                accepted = str(result).endswith("1")
                span.set_attribute("accepted", accepted)
                BRAIN_PRS_USAGE_EVENTS_TOTAL.labels(surface, action_taken, str(accepted).lower()).inc()
                BRAIN_PRS_USAGE_OBSERVE_TOTAL.labels(str(org_id), surface, str(accepted).lower()).inc()
                BRAIN_PRS_USAGE_OBSERVE_LATENCY_MS.labels(str(org_id), surface, "ok").observe(
                    (time.perf_counter() - started) * 1000.0
                )
        except Exception as exc:
            reason = _classify_insert_failure(exc)
            BRAIN_PRS_USAGE_EVENTS_FAILED_TOTAL.labels(reason).inc()
            BRAIN_PRS_USAGE_OBSERVE_TOTAL.labels(str(org_id), surface, "false").inc()
            BRAIN_PRS_USAGE_OBSERVE_LATENCY_MS.labels(str(org_id), surface, "error").observe(
                (time.perf_counter() - started) * 1000.0
            )
            _log.warning(
                "brain.prs.usage.observe_failed",
                org_id=org_id,
                surface=surface,
                action_taken=action_taken,
                reason=reason,
            )


async def prs_signal_sink(*, flags: PRSFlags | None = None) -> PRSSignalSink:
    global _sink_singleton
    async with _sink_lock:
        if _sink_singleton is None:
            _sink_singleton = PRSSignalSink(flags=flags or prs_flags(get_settings()))
    return _sink_singleton
