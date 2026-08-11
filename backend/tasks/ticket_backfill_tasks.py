"""Historical ticket backfill into Brain raw.ticket.

Backfills are best-effort and gated by ``BRAIN_TICKET_BACKFILL``. They reuse
the same ``fork_emit_raw_ticket`` path as live webhooks so the Brain extractor
and linkers see one envelope shape for both historical and fresh events.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from celery_app import celery
from database.db import get_db_session
from database.models.plugin_config_models import PluginConfig

logger = logging.getLogger(__name__)

_PLUGIN_IDS = ("linear", "atlassian_forge_jira")
_PAGE_DELAY_SECONDS = 1.0


def _flags_ok() -> bool:
    try:
        from services.brain_bridge import flags
    except Exception:
        return False
    return bool(getattr(flags, "enabled", False) and getattr(flags, "ticket_backfill", False))


def _run(coro):
    return asyncio.run(coro)


def _connected_ticket_rows() -> list[tuple[int, str]]:
    with get_db_session() as session:
        stmt = (
            select(PluginConfig.org_id, PluginConfig.plugin_id)
            .where(PluginConfig.plugin_id.in_(_PLUGIN_IDS))
            .where(PluginConfig.status == "connected")
            .order_by(PluginConfig.org_id, PluginConfig.plugin_id)
        )
        return [(int(org_id), str(plugin_id)) for org_id, plugin_id in session.execute(stmt).all()]


def _get_plugin(plugin_id: str):
    from plugins.registry import PluginRegistry

    plugin = PluginRegistry.get(plugin_id)
    if plugin is None:
        PluginRegistry.discover_and_register()
        plugin = PluginRegistry.get(plugin_id)
    return plugin


async def _emit_ticket(
    *,
    org_id: int,
    source: str,
    external_id: str,
    title: str,
    status: str | None = None,
    priority: str | None = None,
    assignee: str | None = None,
    labels: list[str] | None = None,
    components: list[str] | None = None,
    url: str | None = None,
    event_time: str | None = None,
) -> None:
    from services.brain_bridge.client import bridge_producer

    normalized_status = (status or "").lower()
    kind = "ticket_closed" if normalized_status in {"done", "closed", "resolved", "canceled", "cancelled"} else "ticket_updated"
    payload = {
        "org_id": org_id,
        "kind": kind,
        "event_time": event_time or datetime.now(UTC).isoformat(),
        "actor": "ticket_backfill",
        "repo": "",
        "source": source,
        "external_id": external_id,
        "payload": {
            "title": title or external_id,
            "summary": None,
            "status": status,
            "priority": priority,
            "assignee": assignee,
            "labels": labels or [],
            "components": components or [],
            "url": url,
        },
        "backfill": True,
    }
    producer = await bridge_producer()
    if producer is not None:
        await producer.send_and_wait("raw.ticket", value=payload, key=org_id)


async def _backfill_linear(org_id: int, plugin) -> int:
    emitted = 0
    issues = await plugin.search_issues(org_id)
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        state = issue.get("state") if isinstance(issue.get("state"), dict) else {}
        assignee = issue.get("assignee") if isinstance(issue.get("assignee"), dict) else {}
        team = issue.get("team") if isinstance(issue.get("team"), dict) else {}
        external_id = str(issue.get("identifier") or issue.get("id") or "")
        if not external_id:
            continue
        await _emit_ticket(
            org_id=org_id,
            source="linear",
            external_id=external_id,
            title=str(issue.get("title") or external_id),
            status=state.get("name"),
            priority=str(issue.get("priority")) if issue.get("priority") is not None else None,
            assignee=assignee.get("name"),
            components=[team.get("key")] if team.get("key") else [],
            url=issue.get("url"),
            event_time=issue.get("updatedAt") or issue.get("createdAt"),
        )
        emitted += 1
    return emitted


async def _backfill_jira(org_id: int, plugin) -> int:
    emitted = 0
    projects = await plugin.list_projects(org_id)
    project_keys = [p.get("key") for p in projects if isinstance(p, dict) and p.get("key")]
    if not project_keys:
        project_keys = [None]
    for project_key in project_keys:
        tickets = await plugin.fetch_tickets(org_id, project_key=project_key, limit=100)
        for ticket in tickets:
            if not isinstance(ticket, dict):
                continue
            external_id = str(ticket.get("key") or ticket.get("id") or "")
            if not external_id:
                continue
            await _emit_ticket(
                org_id=org_id,
                source="jira",
                external_id=external_id,
                title=str(ticket.get("summary") or external_id),
                status=ticket.get("status"),
                assignee=ticket.get("assignee"),
                components=[str(project_key)] if project_key else [],
                url=ticket.get("url"),
            )
            emitted += 1
        time.sleep(_PAGE_DELAY_SECONDS)
    return emitted


@celery.task(name="tasks.ticket_backfill_tasks.backfill_org_tickets")
def backfill_org_tickets(org_id: int, plugin_id: str) -> dict:
    if not _flags_ok():
        return {"status": "skipped", "reason": "flags_off", "org_id": org_id, "plugin_id": plugin_id}
    plugin = _get_plugin(plugin_id)
    if plugin is None:
        return {"status": "skipped", "reason": "plugin_unavailable", "org_id": org_id, "plugin_id": plugin_id}
    try:
        if plugin_id == "linear":
            emitted = _run(_backfill_linear(org_id, plugin))
        elif plugin_id == "atlassian_forge_jira":
            emitted = _run(_backfill_jira(org_id, plugin))
        else:
            return {"status": "skipped", "reason": "unsupported_plugin", "org_id": org_id, "plugin_id": plugin_id}
    except Exception as exc:
        logger.warning("ticket_backfill_failed org=%s plugin=%s err=%s", org_id, plugin_id, exc, exc_info=True)
        return {"status": "error", "org_id": org_id, "plugin_id": plugin_id, "error": str(exc)}
    return {"status": "ok", "org_id": org_id, "plugin_id": plugin_id, "emitted": emitted}


@celery.task(name="tasks.ticket_backfill_tasks.schedule_ticket_backfill")
def schedule_ticket_backfill() -> dict:
    if not _flags_ok():
        return {"status": "skipped", "reason": "flags_off"}
    queued = 0
    for org_id, plugin_id in _connected_ticket_rows():
        backfill_org_tickets.delay(org_id, plugin_id)
        queued += 1
    return {"status": "ok", "queued": queued}


__all__ = ["backfill_org_tickets", "schedule_ticket_backfill"]
