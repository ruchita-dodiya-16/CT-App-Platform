"""Historical knowledge-base backfill into Brain raw.docs."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from celery_app import celery
from database.db import get_db_session
from database.models.plugin_config_models import PluginConfig

logger = logging.getLogger(__name__)

_PLUGIN_IDS = ("notion", "atlassian_forge_confluence")
_PAGE_DELAY_SECONDS = 1.0
_BODY_EXCERPT_LIMIT = 4000


def _flags_ok() -> bool:
    try:
        from services.brain_bridge import flags
    except Exception:
        return False
    return bool(getattr(flags, "enabled", False) and getattr(flags, "docs_backfill", False))


def _run(coro):
    return asyncio.run(coro)


def _connected_docs_rows() -> list[tuple[int, str]]:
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


def _plain_text_from_notion_rich_text(items: list[dict[str, Any]]) -> str:
    return "".join(str(item.get("plain_text") or "") for item in items if isinstance(item, dict))


def _notion_title(page: dict[str, Any]) -> str:
    props = page.get("properties") if isinstance(page.get("properties"), dict) else {}
    for key in ("title", "Name", "Title"):
        prop = props.get(key) if isinstance(props.get(key), dict) else {}
        if prop.get("type") == "title":
            title = _plain_text_from_notion_rich_text(prop.get("title") or [])
            if title:
                return title
    return str(page.get("title") or page.get("id") or "Untitled")


def _notion_blocks_text(blocks: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        body = block.get(btype) if isinstance(block.get(btype), dict) else {}
        rich_text = body.get("rich_text") or body.get("caption") or []
        text = _plain_text_from_notion_rich_text(rich_text)
        if text:
            parts.append(text)
    return "\n".join(parts)[:_BODY_EXCERPT_LIMIT]


def _strip_html(value: str | None) -> str:
    if not value:
        return ""
    without_tags = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", without_tags).strip()[:_BODY_EXCERPT_LIMIT]


async def _emit_doc(
    *,
    org_id: int,
    source: str,
    external_id: str,
    title: str,
    url: str | None = None,
    body_excerpt: str | None = None,
    tags: list[str] | None = None,
    event_time: str | None = None,
) -> None:
    from services.brain_bridge.client import bridge_producer

    payload = {
        "org_id": org_id,
        "kind": "document_updated",
        "event_time": event_time or datetime.now(UTC).isoformat(),
        "actor": "docs_backfill",
        "repo": "",
        "source": source,
        "external_id": external_id,
        "payload": {
            "title": title or external_id,
            "url": url,
            "summary": None,
            "authors": [],
            "tags": tags or [source],
            "body_excerpt": body_excerpt,
        },
        "backfill": True,
    }
    producer = await bridge_producer()
    if producer is not None:
        await producer.send_and_wait("raw.docs", value=payload, key=org_id)


async def _backfill_notion(org_id: int, plugin) -> int:
    emitted = 0
    pages = await plugin.search_pages(org_id, "", limit=500)
    for page_ref in pages:
        if not isinstance(page_ref, dict) or not page_ref.get("id"):
            continue
        page = await plugin.get_page(org_id, str(page_ref["id"]))
        blocks = page.get("blocks") if isinstance(page.get("blocks"), list) else []
        title = _notion_title(page) or str(page_ref.get("title") or page_ref["id"])
        await _emit_doc(
            org_id=org_id,
            source="notion",
            external_id=str(page_ref["id"]),
            title=title,
            url=page.get("url") or page_ref.get("url"),
            body_excerpt=_notion_blocks_text(blocks),
            tags=["notion"],
            event_time=page.get("last_edited_time") or page_ref.get("last_edited_time"),
        )
        emitted += 1
        time.sleep(_PAGE_DELAY_SECONDS)
    return emitted


async def _backfill_confluence(org_id: int, plugin) -> int:
    emitted = 0
    spaces = await plugin.list_spaces(org_id)
    space_keys = [space.get("key") for space in spaces if isinstance(space, dict) and space.get("key")]
    if not space_keys:
        space_keys = [None]
    seen: set[str] = set()
    for space_key in space_keys:
        pages = await plugin.search_pages(org_id, "", space_key=space_key, limit=500)
        for page_ref in pages:
            if not isinstance(page_ref, dict) or not page_ref.get("id"):
                continue
            page_id = str(page_ref["id"])
            if page_id in seen:
                continue
            seen.add(page_id)
            page = await plugin.get_page(org_id, page_id)
            await _emit_doc(
                org_id=org_id,
                source="confluence",
                external_id=page_id,
                title=str(page.get("title") or page_ref.get("title") or page_id),
                url=page.get("url") or page_ref.get("url"),
                body_excerpt=_strip_html(page.get("content")),
                tags=["confluence", str(page.get("space_key") or space_key or "")],
            )
            emitted += 1
            time.sleep(_PAGE_DELAY_SECONDS)
    return emitted


@celery.task(name="tasks.docs_backfill_tasks.backfill_org_docs")
def backfill_org_docs(org_id: int, plugin_id: str) -> dict:
    if not _flags_ok():
        return {"status": "skipped", "reason": "flags_off", "org_id": org_id, "plugin_id": plugin_id}
    plugin = _get_plugin(plugin_id)
    if plugin is None:
        return {"status": "skipped", "reason": "plugin_unavailable", "org_id": org_id, "plugin_id": plugin_id}
    try:
        if plugin_id == "notion":
            emitted = _run(_backfill_notion(org_id, plugin))
        elif plugin_id == "atlassian_forge_confluence":
            emitted = _run(_backfill_confluence(org_id, plugin))
        else:
            return {"status": "skipped", "reason": "unsupported_plugin", "org_id": org_id, "plugin_id": plugin_id}
    except Exception as exc:
        logger.warning("docs_backfill_failed org=%s plugin=%s err=%s", org_id, plugin_id, exc, exc_info=True)
        return {"status": "error", "org_id": org_id, "plugin_id": plugin_id, "error": str(exc)}
    return {"status": "ok", "org_id": org_id, "plugin_id": plugin_id, "emitted": emitted}


@celery.task(name="tasks.docs_backfill_tasks.schedule_docs_backfill")
def schedule_docs_backfill() -> dict:
    if not _flags_ok():
        return {"status": "skipped", "reason": "flags_off"}
    queued = 0
    for org_id, plugin_id in _connected_docs_rows():
        backfill_org_docs.delay(org_id, plugin_id)
        queued += 1
    return {"status": "ok", "queued": queued}


__all__ = ["backfill_org_docs", "schedule_docs_backfill"]
