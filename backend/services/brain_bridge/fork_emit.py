"""Fork-emit helpers — push raw events to Redpanda topics on the existing
platform's hot paths. ALL behind `BRAIN_ENABLED` (or the more specific flag)
and ALL non-blocking — failures are logged and swallowed.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Mapping

from services.brain_bridge.client import (
    bridge_brain_api,
    bridge_producer,
)
from services.brain_bridge.flags import flags

log = logging.getLogger(__name__)


def _fire_and_forget(coro: Any) -> None:
    """Schedule a coroutine without awaiting; safe for sync call sites."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.ensure_future(coro)
        else:
            loop.run_until_complete(coro)
    except RuntimeError:
        try:
            asyncio.run(coro)
        except Exception:
            pass


async def _emit(topic: str, *, key: str | int | None, payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    p = await bridge_producer()
    if p is None:
        return
    try:
        await p.send_and_wait(topic, value=dict(payload), key=key)
    except Exception as exc:
        log.warning(
            "brain_bridge.emit_failed topic=%s err=%s: %s",
            topic,
            type(exc).__name__,
            exc,
        )


# ----------------------------------------------------------------------------
# Public sync wrappers — safe to call from existing FastAPI sync code paths
# ----------------------------------------------------------------------------
def fork_emit_raw_git(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.git", key=payload.get("org_id"), payload=payload))


def fork_emit_raw_ado(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.ado", key=payload.get("org_id"), payload=payload))


def fork_emit_raw_ide(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.ide", key=payload.get("org_id"), payload=payload))


def fork_emit_raw_chat(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.chat", key=payload.get("org_id"), payload=payload))


def fork_emit_governance_verdict(payload: Mapping[str, Any]) -> None:
    if not flags.governance:
        return
    _fire_and_forget(_emit("raw.governance", key=payload.get("org_id"), payload=payload))


def fork_emit_access_grant_atom(payload: Mapping[str, Any]) -> None:
    if not flags.governance:
        return
    _fire_and_forget(_emit("raw.governance", key=payload.get("org_id"), payload=payload))


def fork_emit_expertise_atom(payload: Mapping[str, Any]) -> None:
    if not flags.governance:
        return
    _fire_and_forget(_emit("raw.governance", key=payload.get("org_id"), payload=payload))


def fork_emit_jit_access_atom(payload: Mapping[str, Any]) -> None:
    if not flags.governance:
        return
    _fire_and_forget(_emit("raw.governance", key=payload.get("org_id"), payload=payload))


def fork_emit_meeting_decision_atom(payload: Mapping[str, Any]) -> None:
    if not flags.governance:
        return
    _fire_and_forget(_emit("raw.governance", key=payload.get("org_id"), payload=payload))


def fork_emit_permission_request_atom(payload: Mapping[str, Any]) -> None:
    if not flags.governance:
        return
    _fire_and_forget(_emit("raw.governance", key=payload.get("org_id"), payload=payload))


def fork_emit_person_atom(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.chat", key=payload.get("org_id"), payload=payload))


def fork_emit_policy_atom(payload: Mapping[str, Any]) -> None:
    """Emit a policy create/update event so the Brain stores a PolicyAtom."""
    if not flags.governance:
        return
    _fire_and_forget(_emit("raw.governance", key=payload.get("org_id"), payload=payload))


def fork_emit_pa_atoms(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.pa", key=payload.get("org_id"), payload=payload))


def fork_emit_raw_ticket(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.ticket", key=payload.get("org_id"), payload=payload))


def fork_emit_raw_docs(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.docs", key=payload.get("org_id"), payload=payload))


def fork_emit_raw_runtime(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.runtime", key=payload.get("org_id"), payload=payload))


def fork_emit_raw_scan(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.scan", key=payload.get("org_id"), payload=payload))


def fork_emit_raw_customer(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.customer", key=payload.get("org_id"), payload=payload))


def fork_emit_raw_cloud_audit(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.cloud_audit", key=payload.get("org_id"), payload=payload))


def fork_emit_raw_infra(payload: Mapping[str, Any]) -> None:
    if not flags.enabled:
        return
    _fire_and_forget(_emit("raw.infra", key=payload.get("org_id"), payload=payload))


def prewarm_pr(*, org_id: int, pr_id: str, jwt: str | None = None) -> None:
    """POST /v1/prewarm/pr/{pr_id} — fire-and-forget (no await)."""
    if not flags.pr_analysis and not flags.change_view:
        return
    client = bridge_brain_api()
    _fire_and_forget(
        client.post(
            f"/v1/prewarm/pr/{pr_id}",
            {"org_id": org_id},
            jwt=jwt,
        )
    )


__all__ = [
    "fork_emit_access_grant_atom",
    "fork_emit_expertise_atom",
    "fork_emit_governance_verdict",
    "fork_emit_jit_access_atom",
    "fork_emit_meeting_decision_atom",
    "fork_emit_pa_atoms",
    "fork_emit_permission_request_atom",
    "fork_emit_person_atom",
    "fork_emit_policy_atom",
    "fork_emit_raw_ado",
    "fork_emit_raw_chat",
    "fork_emit_raw_cloud_audit",
    "fork_emit_raw_customer",
    "fork_emit_raw_docs",
    "fork_emit_raw_git",
    "fork_emit_raw_ide",
    "fork_emit_raw_infra",
    "fork_emit_raw_runtime",
    "fork_emit_raw_scan",
    "fork_emit_raw_ticket",
    "prewarm_pr",
]
