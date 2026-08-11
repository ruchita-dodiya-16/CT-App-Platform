"""Brain-driven proactive Slack notifications (plan §4.6 §J.9).

This module is the dispatch hub for the 7 trigger types Brain can
surface as atom-change events. Each trigger maps to one rule on
:class:`BrainProactiveRouter`. Every rule:

1. Checks its per-trigger feature flag.
2. Resolves the right Slack target (DM, channel, or a new channel
   for incidents).
3. Renders a small block-kit message.
4. Calls :func:`_send` which delegates to the org's
   ChatIntegrationService.

The rules engine itself is deliberately tiny so we can iterate on the
trigger semantics without touching transport. A Redis-backed dedupe
key (org_id + trigger + atom_id + window) prevents duplicate posts
when Brain replays the same atom-change event.
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger(__name__)


# 5-minute dedupe window. Plenty of room for retries, but short
# enough that a *new* atom version with the same id (e.g. a Threat
# upgraded from high → critical) still notifies.
_DEDUPE_TTL_SECONDS = 300


# ─────────────────────────────────────────────────────────────────────────────
# Dedupe
# ─────────────────────────────────────────────────────────────────────────────
def _dedupe_key(org_id: int, trigger: str, atom_id: str, extra: str = "") -> str:
    raw = f"{org_id}:{trigger}:{atom_id}:{extra}".encode("utf-8")
    return "brain_proactive:" + hashlib.sha1(raw).hexdigest()  # noqa: S324 (non-crypto)


def _was_recently_sent(key: str) -> bool:
    """Return True if a notification with this key was sent in the window.

    Uses Redis SETNX-with-EX so a race between two workers still only
    posts once. Falls back to "not recently sent" if Redis is down so
    that an outage doesn't suppress important alerts.
    """
    try:
        from core.redis_pool import get_redis

        r = get_redis()
        # SET NX EX is atomic — the first writer wins.
        ok = r.set(key, "1", nx=True, ex=_DEDUPE_TTL_SECONDS)
        return not bool(ok)
    except Exception:
        logger.debug("redis dedupe failed, allowing send", exc_info=True)
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Transport
# ─────────────────────────────────────────────────────────────────────────────
async def _send(
    *,
    org_id: int,
    target_channel: Optional[str],
    text: str,
    blocks: Optional[list[dict[str, Any]]] = None,
) -> dict:
    """Deliver a message via the org's ChatIntegrationService."""
    try:
        from services.chat_integration_service import ChatIntegrationService
    except Exception:
        logger.debug("chat integration service unavailable", exc_info=True)
        return {"ok": False, "error": "chat_unavailable"}
    try:
        if target_channel:
            return await ChatIntegrationService.send_message(
                org_id, target_channel, text, blocks=blocks
            )
        return await ChatIntegrationService.send_notification(
            org_id, text, blocks=blocks
        )
    except Exception:
        logger.warning("proactive notify failed", exc_info=True)
        return {"ok": False, "error": "send_failed"}


# ─────────────────────────────────────────────────────────────────────────────
# Rule data
# ─────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class AtomEvent:
    """Brain-emitted change event for a single atom."""

    org_id: int
    atom_type: str
    atom_id: str
    payload: dict[str, Any]
    # ``transition`` is what fired the rule, e.g. "created", "severity_up",
    # "status:blocked->ready". Brain provides this verbatim; we never
    # try to infer it from the payload alone.
    transition: str


RuleFn = Callable[[AtomEvent], Awaitable[Optional[dict[str, Any]]]]


# ─────────────────────────────────────────────────────────────────────────────
# Router
# ─────────────────────────────────────────────────────────────────────────────
class BrainProactiveRouter:
    """Dispatch one :class:`AtomEvent` through the matching rule.

    Rules are registered in :meth:`__init__` so the registration is
    explicit and grep-able. Each rule returns ``None`` when nothing
    should be sent and a result dict otherwise (used in tests).
    """

    def __init__(self) -> None:
        self._rules: dict[tuple[str, str], RuleFn] = {
            ("ThreatAtom", "severity_critical"): self._rule_threat_critical,
            ("IncidentAtom", "created"): self._rule_incident_created,
            ("ChangeAtom", "status:blocked->ready"): self._rule_change_ready,
            ("TicketAtom", "priority_p0"): self._rule_ticket_p0,
            ("CommitmentAtom", "near_expiry"): self._rule_commitment_expiry,
            ("PolicyAtom", "updated"): self._rule_policy_updated,
            ("MeetingDecisionAtom", "overrides_adr"): self._rule_meeting_override,
        }

    async def dispatch(self, event: AtomEvent) -> Optional[dict[str, Any]]:
        try:
            from services.brain_bridge import flags
        except Exception:
            return None
        if not getattr(flags, "proactive", False):
            return {"status": "skipped", "reason": "proactive_off"}
        rule = self._rules.get((event.atom_type, event.transition))
        if rule is None:
            return None
        key = _dedupe_key(event.org_id, event.transition, event.atom_id)
        if _was_recently_sent(key):
            return {"status": "deduped", "key": key}
        return await rule(event)

    # ── Trigger rules ──────────────────────────────────────────────────
    @staticmethod
    def _flag_on(name: str) -> bool:
        try:
            from services.brain_bridge import flags

            return bool(getattr(flags, name, False))
        except Exception:
            return False

    async def _rule_threat_critical(self, event: AtomEvent) -> Optional[dict]:
        if not self._flag_on("proactive_threat_critical"):
            return {"status": "skipped", "reason": "flag_off"}
        owner = (event.payload.get("owner") or {}).get("slack_id")
        title = event.payload.get("title") or event.atom_id
        text = f":rotating_light: Critical threat surfaced: *{title}*"
        return await _send(
            org_id=event.org_id, target_channel=owner, text=text, blocks=None
        )

    async def _rule_incident_created(self, event: AtomEvent) -> Optional[dict]:
        if not self._flag_on("proactive_incident_channel"):
            return {"status": "skipped", "reason": "flag_off"}
        incident_id = event.payload.get("incident_id") or event.atom_id
        # Auto-create #incident-<id> is delegated to a helper because
        # the Slack create-channel call lives on the plugin object;
        # we keep the rule body small + testable.
        channel = await _ensure_incident_channel(event.org_id, incident_id)
        if not channel:
            return {"status": "failed", "reason": "channel_create_failed"}
        text = (
            f":fire: New incident *{incident_id}* opened\n"
            f"timeline: {event.payload.get('timeline_url') or 'n/a'}\n"
            f"runbook: {event.payload.get('runbook_url') or 'n/a'}\n"
            f"on-call: {event.payload.get('on_call') or 'n/a'}\n"
            f"customer impact: {event.payload.get('customer_impact') or 'n/a'}"
        )
        return await _send(
            org_id=event.org_id, target_channel=channel, text=text, blocks=None
        )

    async def _rule_change_ready(self, event: AtomEvent) -> Optional[dict]:
        if not self._flag_on("proactive_change_blocked"):
            return {"status": "skipped", "reason": "flag_off"}
        author = (event.payload.get("author") or {}).get("slack_id")
        cid = event.payload.get("change_id") or event.atom_id
        text = f":white_check_mark: Change `{cid}` is now ready to ship"
        return await _send(
            org_id=event.org_id, target_channel=author, text=text, blocks=None
        )

    async def _rule_ticket_p0(self, event: AtomEvent) -> Optional[dict]:
        if not self._flag_on("proactive_ticket_p0"):
            return {"status": "skipped", "reason": "flag_off"}
        owner = (event.payload.get("owner") or {}).get("slack_id")
        ticket = event.payload.get("key") or event.atom_id
        title = event.payload.get("title") or ""
        text = f":red_circle: P0 ticket *{ticket}* assigned to you\n{title}"
        return await _send(
            org_id=event.org_id, target_channel=owner, text=text, blocks=None
        )

    async def _rule_commitment_expiry(self, event: AtomEvent) -> Optional[dict]:
        if not self._flag_on("proactive_commitment_expiry"):
            return {"status": "skipped", "reason": "flag_off"}
        cs_owner = (event.payload.get("cs_owner") or {}).get("slack_id")
        customer = event.payload.get("customer") or "customer"
        due = event.payload.get("due_at") or "soon"
        text = (
            f":hourglass: Commitment to *{customer}* nears expiry (`{due}`).\n"
            "Open commitment: " + str(event.payload.get("title") or event.atom_id)
        )
        return await _send(
            org_id=event.org_id, target_channel=cs_owner, text=text, blocks=None
        )

    async def _rule_policy_updated(self, event: AtomEvent) -> Optional[dict]:
        if not self._flag_on("proactive_policy_updated"):
            return {"status": "skipped", "reason": "flag_off"}
        # Notify each PR owner whose open PR is in-scope for the policy.
        results = []
        for owner in (event.payload.get("scope_pr_owners") or []):
            slack_id = (owner or {}).get("slack_id")
            if not slack_id:
                continue
            text = (
                f":scroll: Policy *{event.payload.get('title') or event.atom_id}* updated. "
                "Re-verify your open PR."
            )
            results.append(
                await _send(org_id=event.org_id, target_channel=slack_id, text=text)
            )
        return {"status": "ok", "delivered": len(results)}

    async def _rule_meeting_override(self, event: AtomEvent) -> Optional[dict]:
        if not self._flag_on("proactive_meeting_override"):
            return {"status": "skipped", "reason": "flag_off"}
        results = []
        for owner in (event.payload.get("scope_pr_owners") or []):
            slack_id = (owner or {}).get("slack_id")
            if not slack_id:
                continue
            text = (
                f":memo: Meeting decision *{event.payload.get('title') or event.atom_id}* "
                "now overrides the previous ADR. Re-verify your open PR."
            )
            results.append(
                await _send(org_id=event.org_id, target_channel=slack_id, text=text)
            )
        return {"status": "ok", "delivered": len(results)}


# ─────────────────────────────────────────────────────────────────────────────
# Public entry points
# ─────────────────────────────────────────────────────────────────────────────
_router: Optional[BrainProactiveRouter] = None


def _get_router() -> BrainProactiveRouter:
    global _router
    if _router is None:
        _router = BrainProactiveRouter()
    return _router


async def handle_atom_change(event: AtomEvent) -> Optional[dict]:
    """Entrypoint called by the Brain bridge subscriber."""
    return await _get_router().dispatch(event)


async def _ensure_incident_channel(org_id: int, incident_id: str) -> Optional[str]:
    """Create (or look up) a dedicated #incident-<id> Slack channel."""
    try:
        from plugins.registry import PluginRegistry

        plugin = PluginRegistry.get("slack")
        if plugin is None:
            return None
        if hasattr(plugin, "create_channel"):
            res = await plugin.create_channel(  # type: ignore[attr-defined]
                org_id=org_id,
                name=f"incident-{incident_id}",
                is_private=False,
            )
            return (res or {}).get("channel_id")
    except Exception:
        logger.debug("incident channel create failed", exc_info=True)
    return None


def _reset_for_tests() -> None:
    """Reset the module-level router singleton (test-only)."""
    global _router
    _router = None
    # Best-effort flush of dedupe state. Ignored if redis is unavailable.
    try:
        from core.redis_pool import get_redis

        r = get_redis()
        keys = list(r.scan_iter(match="brain_proactive:*"))
        if keys:
            r.delete(*keys)
    except Exception:
        pass


# Marker used by some tests (assert send happened "recently enough").
_LAST_SENT_AT: float | None = None


def _stamp_sent() -> None:
    global _LAST_SENT_AT
    _LAST_SENT_AT = time.time()


__all__ = [
    "AtomEvent",
    "BrainProactiveRouter",
    "handle_atom_change",
]
