"""Confluence-specific event processing for the Atlassian Forge internal plugin."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict

if TYPE_CHECKING:
    from plugins.platform.atlassian_forge.event_normalizer import NormalizedEvent

logger = logging.getLogger(__name__)


async def process_page_created(org_id: int, event: "NormalizedEvent") -> Dict[str, Any]:
    """Handle a Confluence page created event."""
    logger.info(
        "confluence_event page_created org_id=%s id=%s title=%s actor=%s",
        org_id,
        event.entity_id,
        event.title,
        event.actor,
    )
    return {
        "action": "page_created",
        "org_id": org_id,
        "id": event.entity_id,
        "title": event.title,
        "url": event.entity_url,
    }


async def process_page_updated(org_id: int, event: "NormalizedEvent") -> Dict[str, Any]:
    """Handle a Confluence page updated event."""
    logger.info(
        "confluence_event page_updated org_id=%s id=%s actor=%s",
        org_id,
        event.entity_id,
        event.actor,
    )
    return {
        "action": "page_updated",
        "org_id": org_id,
        "id": event.entity_id,
    }


async def process_page_deleted(org_id: int, event: "NormalizedEvent") -> Dict[str, Any]:
    """Handle a Confluence page deleted event."""
    logger.info("confluence_event page_deleted org_id=%s id=%s", org_id, event.entity_id)
    return {"action": "page_deleted", "org_id": org_id, "id": event.entity_id}


async def dispatch_event(org_id: int, event: "NormalizedEvent") -> Dict[str, Any]:
    """Dispatch a normalized Confluence event to the correct handler."""
    from plugins.platform.atlassian_forge.event_normalizer import (
        EVT_BLOG_CREATED,
        EVT_PAGE_CREATED,
        EVT_PAGE_DELETED,
        EVT_PAGE_UPDATED,
    )

    handlers = {
        EVT_PAGE_CREATED: process_page_created,
        EVT_PAGE_UPDATED: process_page_updated,
        EVT_PAGE_DELETED: process_page_deleted,
        EVT_BLOG_CREATED: process_page_created,  # treat blog as page for now
    }

    handler = handlers.get(event.event_type)
    if handler is None:
        logger.debug("confluence_event_unhandled type=%s", event.event_type)
        return {"action": "ignored", "event_type": event.event_type}

    return await handler(org_id, event)
