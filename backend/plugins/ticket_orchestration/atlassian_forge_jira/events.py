"""Jira-specific event processing for the Atlassian Forge internal plugin.

Processes normalized events from the shared AtlassianForgePlugin and converts
them into platform-internal actions (e.g. enriching context, triggering brain
ingest, updating project metadata).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict

if TYPE_CHECKING:
    from plugins.platform.atlassian_forge.event_normalizer import NormalizedEvent

logger = logging.getLogger(__name__)


async def process_issue_created(org_id: int, event: "NormalizedEvent") -> Dict[str, Any]:
    """Handle a Jira issue created event."""
    issue_key = event.entity_id
    logger.info(
        "jira_event issue_created org_id=%s key=%s title=%s actor=%s",
        org_id,
        issue_key,
        event.title,
        event.actor,
    )
    return {
        "action": "issue_created",
        "org_id": org_id,
        "key": issue_key,
        "title": event.title,
    }


async def process_issue_updated(org_id: int, event: "NormalizedEvent") -> Dict[str, Any]:
    """Handle a Jira issue updated event."""
    issue_key = event.entity_id
    logger.info(
        "jira_event issue_updated org_id=%s key=%s actor=%s",
        org_id,
        issue_key,
        event.actor,
    )
    return {
        "action": "issue_updated",
        "org_id": org_id,
        "key": issue_key,
    }


async def process_issue_deleted(org_id: int, event: "NormalizedEvent") -> Dict[str, Any]:
    """Handle a Jira issue deleted event."""
    logger.info("jira_event issue_deleted org_id=%s key=%s", org_id, event.entity_id)
    return {"action": "issue_deleted", "org_id": org_id, "key": event.entity_id}


async def dispatch_event(org_id: int, event: "NormalizedEvent") -> Dict[str, Any]:
    """Dispatch a normalized Jira event to the correct handler."""
    from plugins.platform.atlassian_forge.event_normalizer import (
        EVT_ISSUE_CREATED,
        EVT_ISSUE_DELETED,
        EVT_ISSUE_UPDATED,
    )

    handlers = {
        EVT_ISSUE_CREATED: process_issue_created,
        EVT_ISSUE_UPDATED: process_issue_updated,
        EVT_ISSUE_DELETED: process_issue_deleted,
    }

    handler = handlers.get(event.event_type)
    if handler is None:
        logger.debug("jira_event_unhandled type=%s", event.event_type)
        return {"action": "ignored", "event_type": event.event_type}

    return await handler(org_id, event)
