"""Slack ingestion Celery tasks (plan §4.6).

Tasks
-----

* ``sync_person_atoms_for_org`` — pulls ``users.list`` for one org, emits
  one :class:`PersonAtom`-shaped envelope per non-bot member.
* ``sync_person_atoms_all_orgs`` — beat target; fans out per-org tasks.
* ``backfill_channel_history`` — pages through ``conversations.history``
  for one (org, channel) and re-emits old messages with ``backfill=true``
  so the extractor knows not to trigger downstream alerts.
* ``schedule_history_backfill`` — beat target; enqueues one
  ``backfill_channel_history`` per opted-in channel.

All tasks short-circuit when ``flags.slack`` (or the per-feature flag)
is off so a misconfigured prod environment stays silent.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Optional

import httpx
from sqlalchemy import select

from celery_app import celery
from database.db import get_db_session

logger = logging.getLogger(__name__)


SLACK_API = "https://slack.com/api"
# Slack Web API tier-3 calls (users.list, conversations.history) are
# capped at ~50 req/min per workspace. We sleep this long between pages
# to stay well under the published limit.
_PAGE_DELAY_SECONDS = 1.2
# Hard cap on pages we'll walk in one task invocation. Beat re-runs
# pick up where the cursor left off.
_MAX_PAGES = 50


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────
def _flags_ok(feature: str) -> bool:
    try:
        from services.brain_bridge import flags
    except Exception:
        return False
    if not getattr(flags, "enabled", False):
        return False
    if not getattr(flags, "slack", False):
        return False
    if feature and not getattr(flags, feature, False):
        return False
    return True


def _resolve_bot_token(org_id: int) -> Optional[str]:
    """Fetch the stored Slack bot token for an org, with env fallback."""
    try:
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, "slack")
            if row and row.config:
                tok = (row.config.get("bot_token") or row.config.get("access_token") or "").strip()
                if tok:
                    return tok
    except Exception:
        logger.debug("slack token lookup failed for org=%s", org_id, exc_info=True)
    tok = (os.getenv("SLACK_BOT_TOKEN") or "").strip()
    return tok or None


def _list_orgs_with_slack() -> list[int]:
    """Return org_ids that have a connected Slack plugin row."""
    try:
        from database.models.plugin_config_models import PluginConfig
    except Exception:
        return []
    try:
        with get_db_session() as session:
            stmt = select(PluginConfig.org_id).where(PluginConfig.plugin_id == "slack")
            return [row[0] for row in session.execute(stmt).all()]
    except Exception:
        logger.debug("slack org enumeration failed", exc_info=True)
        return []


def _slack_get(token: str, endpoint: str, params: dict[str, Any]) -> dict:
    """Synchronous wrapper around a Slack GET (we're inside Celery)."""
    with httpx.Client(timeout=15) as client:
        resp = client.get(
            f"{SLACK_API}/{endpoint}",
            headers={"Authorization": f"Bearer {token}"},
            params=params,
        )
        return resp.json()


# ─────────────────────────────────────────────────────────────────────────────
# PersonAtom sync (plan §4.6)
# ─────────────────────────────────────────────────────────────────────────────
@celery.task(name="tasks.slack_tasks.sync_person_atoms_for_org")
def sync_person_atoms_for_org(org_id: int) -> dict:
    """Walk ``users.list`` and emit one PersonAtom envelope per member."""
    if not _flags_ok(feature=""):
        return {"status": "skipped", "reason": "flags_off", "org_id": org_id}
    token = _resolve_bot_token(org_id)
    if not token:
        return {"status": "skipped", "reason": "no_token", "org_id": org_id}

    from services.brain_bridge import fork_emit_person_atom

    emitted = 0
    cursor: Optional[str] = None
    for _ in range(_MAX_PAGES):
        params: dict[str, Any] = {"limit": 200}
        if cursor:
            params["cursor"] = cursor
        data = _slack_get(token, "users.list", params)
        if not data.get("ok"):
            logger.warning(
                "users.list failed org=%s error=%s", org_id, data.get("error")
            )
            break
        for member in data.get("members") or []:
            # Skip the workspace primary owner pseudo-user and deleted accounts.
            if member.get("deleted") or member.get("id") in ("USLACKBOT",):
                continue
            profile = member.get("profile") or {}
            fork_emit_person_atom(
                {
                    "org_id": org_id,
                    "person_id": f"slack:{member.get('id')}",
                    "slack_user_id": member.get("id"),
                    "display_name": profile.get("display_name")
                    or profile.get("real_name")
                    or member.get("name"),
                    "real_name": profile.get("real_name") or member.get("real_name"),
                    "email": profile.get("email"),
                    "title": profile.get("title"),
                    "teams": [member.get("team_id")] if member.get("team_id") else [],
                    "timezone": member.get("tz") or profile.get("tz"),
                    "is_bot": bool(member.get("is_bot") or member.get("is_app_user")),
                }
            )
            emitted += 1
        cursor = (data.get("response_metadata") or {}).get("next_cursor") or None
        if not cursor:
            break
        time.sleep(_PAGE_DELAY_SECONDS)
    logger.info("person_atom_sync org=%s emitted=%s", org_id, emitted)
    return {"status": "ok", "org_id": org_id, "emitted": emitted}


@celery.task(name="tasks.slack_tasks.sync_person_atoms_all_orgs")
def sync_person_atoms_all_orgs() -> dict:
    org_ids = _list_orgs_with_slack()
    for org_id in org_ids:
        sync_person_atoms_for_org.delay(org_id)
    return {"status": "ok", "queued": len(org_ids)}


# ─────────────────────────────────────────────────────────────────────────────
# Channel history backfill (plan §4.6)
# ─────────────────────────────────────────────────────────────────────────────
@celery.task(name="tasks.slack_tasks.backfill_channel_history")
def backfill_channel_history(
    org_id: int,
    channel_id: str,
    *,
    oldest: Optional[float] = None,
    max_pages: int = _MAX_PAGES,
) -> dict:
    """Page through ``conversations.history`` and re-emit as raw.chat.

    The envelopes get ``backfill=True`` so the extractor knows to skip
    any downstream "fresh message" alert paths (proactive notifications,
    incident creation, etc.).
    """
    if not _flags_ok(feature="slack_backfill"):
        return {"status": "skipped", "reason": "flags_off"}
    token = _resolve_bot_token(org_id)
    if not token:
        return {"status": "skipped", "reason": "no_token", "org_id": org_id}

    from services.brain_bridge import fork_emit_raw_chat

    emitted = 0
    cursor: Optional[str] = None
    for _ in range(max_pages):
        params: dict[str, Any] = {"channel": channel_id, "limit": 200}
        if cursor:
            params["cursor"] = cursor
        if oldest is not None:
            params["oldest"] = oldest
        data = _slack_get(token, "conversations.history", params)
        if not data.get("ok"):
            logger.warning(
                "conversations.history failed org=%s channel=%s error=%s",
                org_id,
                channel_id,
                data.get("error"),
            )
            break
        for msg in data.get("messages") or []:
            ts = msg.get("ts")
            thread_ts = msg.get("thread_ts")
            is_thread_reply = bool(thread_ts) and thread_ts != ts
            fork_emit_raw_chat(
                {
                    "kind": "thread_message" if is_thread_reply else "message",
                    "org_id": org_id,
                    "channel": channel_id,
                    "user": msg.get("user"),
                    "text": msg.get("text") or "",
                    "ts": ts,
                    "thread_ts": thread_ts,
                    "thread_root_id": thread_ts if is_thread_reply else None,
                    "event_time": ts,
                    "backfill": True,
                }
            )
            emitted += 1
        cursor = (data.get("response_metadata") or {}).get("next_cursor") or None
        if not cursor or not data.get("has_more"):
            break
        time.sleep(_PAGE_DELAY_SECONDS)
    logger.info(
        "history_backfill org=%s channel=%s emitted=%s", org_id, channel_id, emitted
    )
    return {
        "status": "ok",
        "org_id": org_id,
        "channel_id": channel_id,
        "emitted": emitted,
    }


@celery.task(name="tasks.slack_tasks.schedule_history_backfill")
def schedule_history_backfill() -> dict:
    """Fan out backfill tasks for every opted-in channel of every org."""
    if not _flags_ok(feature="slack_backfill"):
        return {"status": "skipped", "reason": "flags_off"}
    try:
        from services.org_slack_channels_service import OrgSlackChannelService
    except Exception:
        return {"status": "skipped", "reason": "service_unavailable"}
    queued = 0
    for org_id in _list_orgs_with_slack():
        for channel_id in OrgSlackChannelService.opted_in_channels(org_id=org_id):
            backfill_channel_history.delay(org_id, channel_id)
            queued += 1
    return {"status": "ok", "queued": queued}


__all__ = [
    "sync_person_atoms_for_org",
    "sync_person_atoms_all_orgs",
    "backfill_channel_history",
    "schedule_history_backfill",
]
