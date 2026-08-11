"""Forge product event normalizer.

Maps inbound Forge webhook payloads to CognitivTrust's internal
``NormalizedEvent`` format.  Uses a registry pattern so that new event
types can be added without modifying the core routing logic.

Event types are resolved from ``x-forge-event-type`` (legacy/tests) or the
Forge payload ``eventType`` AVI (``manifest.yml`` trigger modules).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

# Internal event type constants (source of truth for downstream consumers)
EVT_ISSUE_CREATED = "issue.created"
EVT_ISSUE_UPDATED = "issue.updated"
EVT_ISSUE_DELETED = "issue.deleted"
EVT_ISSUE_COMMENT_CREATED = "issue.comment.created"
EVT_ISSUE_COMMENT_UPDATED = "issue.comment.updated"
EVT_SPRINT_CREATED = "sprint.created"
EVT_SPRINT_UPDATED = "sprint.updated"
EVT_PAGE_CREATED = "page.created"
EVT_PAGE_UPDATED = "page.updated"
EVT_PAGE_DELETED = "page.deleted"
EVT_BLOG_CREATED = "blog.created"
EVT_COMMENT_CREATED = "comment.created"
EVT_LIFECYCLE_INSTALLED = "app.installed"
EVT_LIFECYCLE_UNINSTALLED = "app.uninstalled"
EVT_LIFECYCLE_UPGRADED = "app.upgraded"
EVT_HEARTBEAT = "heartbeat"

# Plugin IDs for source attribution
_PLUGIN_JIRA = "atlassian_forge_jira"
_PLUGIN_CONFLUENCE = "atlassian_forge_confluence"
_PLUGIN_FORGE = "atlassian_forge"


@dataclass
class NormalizedEvent:
    """CognitivTrust internal event representation from a Forge webhook."""

    source_plugin_id: str
    event_type: str
    entity_id: Optional[str]
    entity_url: Optional[str]
    title: Optional[str]
    actor: Optional[str]
    payload: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


# Handler type alias
_Handler = Callable[[dict[str, Any]], NormalizedEvent]


def _jira_issue(event_type: str) -> _Handler:
    def _handle(payload: dict[str, Any]) -> NormalizedEvent:
        issue = payload.get("issue", {})
        fields = issue.get("fields", {})
        actor = payload.get("user", {}).get("displayName") or payload.get("user", {}).get("accountId")
        return NormalizedEvent(
            source_plugin_id=_PLUGIN_JIRA,
            event_type=event_type,
            entity_id=issue.get("key") or issue.get("id"),
            entity_url=issue.get("self"),
            title=fields.get("summary"),
            actor=actor,
            payload=payload,
        )

    return _handle


def _confluence_page(event_type: str) -> _Handler:
    def _handle(payload: dict[str, Any]) -> NormalizedEvent:
        page = payload.get("page", {}) or payload.get("blogPost", {})
        actor = payload.get("actor", {}).get("displayName") or payload.get("actor", {}).get("accountId")
        return NormalizedEvent(
            source_plugin_id=_PLUGIN_CONFLUENCE,
            event_type=event_type,
            entity_id=str(page.get("id", "")),
            entity_url=page.get("_links", {}).get("webui"),
            title=page.get("title"),
            actor=actor,
            payload=payload,
        )

    return _handle


def _lifecycle(event_type: str) -> _Handler:
    def _handle(payload: dict[str, Any]) -> NormalizedEvent:
        return NormalizedEvent(
            source_plugin_id=_PLUGIN_FORGE,
            event_type=event_type,
            entity_id=payload.get("installationId"),
            entity_url=None,
            title=None,
            actor=None,
            payload=payload,
        )

    return _handle


def _jira_sprint(event_type: str) -> _Handler:
    def _handle(payload: dict[str, Any]) -> NormalizedEvent:
        sprint = payload.get("sprint", {})
        return NormalizedEvent(
            source_plugin_id=_PLUGIN_JIRA,
            event_type=event_type,
            entity_id=str(sprint.get("id", "")),
            entity_url=None,
            title=sprint.get("name"),
            actor=payload.get("atlassianId"),
            payload=payload,
        )

    return _handle


def _heartbeat(_payload: dict[str, Any]) -> NormalizedEvent:
    return NormalizedEvent(
        source_plugin_id=_PLUGIN_FORGE,
        event_type=EVT_HEARTBEAT,
        entity_id=None,
        entity_url=None,
        title=None,
        actor=None,
        payload=_payload,
    )


# Registry: resolved event key → handler function
_REGISTRY: dict[str, _Handler] = {
    # Legacy header aliases (tests / manual calls)
    "jira:issueCreated": _jira_issue(EVT_ISSUE_CREATED),
    "jira:issueUpdated": _jira_issue(EVT_ISSUE_UPDATED),
    "jira:issueDeleted": _jira_issue(EVT_ISSUE_DELETED),
    "jira:issueCommentCreated": _jira_issue(EVT_ISSUE_COMMENT_CREATED),
    "jira:issueCommentUpdated": _jira_issue(EVT_ISSUE_COMMENT_UPDATED),
    "jira:sprintCreated": _jira_sprint(EVT_SPRINT_CREATED),
    "jira:sprintUpdated": _jira_sprint(EVT_SPRINT_UPDATED),
    "confluence:pageCreated": _confluence_page(EVT_PAGE_CREATED),
    "confluence:pageUpdated": _confluence_page(EVT_PAGE_UPDATED),
    "confluence:pageDeleted": _confluence_page(EVT_PAGE_DELETED),
    "confluence:blogCreated": _confluence_page(EVT_BLOG_CREATED),
    "confluence:commentCreated": _confluence_page(EVT_COMMENT_CREATED),
    "lifecycle": _lifecycle(EVT_LIFECYCLE_INSTALLED),
    "heartbeat": _heartbeat,
    # Forge AVI event identifiers (manifest trigger modules)
    "avi:jira:created:issue": _jira_issue(EVT_ISSUE_CREATED),
    "avi:jira:updated:issue": _jira_issue(EVT_ISSUE_UPDATED),
    "avi:jira:deleted:issue": _jira_issue(EVT_ISSUE_DELETED),
    "avi:jira:commented:issue": _jira_issue(EVT_ISSUE_COMMENT_CREATED),
    "avi:jira:deleted:comment": _jira_issue(EVT_ISSUE_COMMENT_CREATED),
    "avi:jira-software:created:sprint": _jira_sprint(EVT_SPRINT_CREATED),
    "avi:jira-software:updated:sprint": _jira_sprint(EVT_SPRINT_UPDATED),
    "avi:confluence:created:page": _confluence_page(EVT_PAGE_CREATED),
    "avi:confluence:updated:page": _confluence_page(EVT_PAGE_UPDATED),
    "avi:confluence:deleted:page": _confluence_page(EVT_PAGE_DELETED),
    "avi:confluence:created:blogpost": _confluence_page(EVT_BLOG_CREATED),
    "avi:confluence:created:comment": _confluence_page(EVT_COMMENT_CREATED),
    "avi:forge:installed:app": _lifecycle(EVT_LIFECYCLE_INSTALLED),
    "avi:forge:upgraded:app": _lifecycle(EVT_LIFECYCLE_UPGRADED),
    "avi:forge:app:installed": _lifecycle(EVT_LIFECYCLE_INSTALLED),
    "avi:forge:app:uninstalled": _lifecycle(EVT_LIFECYCLE_UNINSTALLED),
    "avi:forge:app:upgraded": _lifecycle(EVT_LIFECYCLE_UPGRADED),
}

_LIFECYCLE_AVIS = frozenset(
    {
        "lifecycle",
        "avi:forge:installed:app",
        "avi:forge:upgraded:app",
        "avi:forge:app:installed",
        "avi:forge:app:uninstalled",
        "avi:forge:app:upgraded",
    }
)

_HEARTBEAT_MODULE_KEYS = frozenset({"forge-heartbeat"})


class ForgeEventNormalizer:
    """Normalizes Forge webhook payloads into CognitivTrust internal events.

    Usage::

        normalizer = ForgeEventNormalizer()
        event_type = normalizer.resolve_event_type(headers, payload)
        event = normalizer.normalize(event_type, payload)
    """

    @staticmethod
    def resolve_event_type(headers: dict[str, Any], payload: dict[str, Any]) -> str:
        """Resolve the Forge event key from headers and/or payload."""
        header_type = (headers.get("x-forge-event-type") or "").strip()
        if header_type:
            return header_type

        avi = (payload.get("eventType") or payload.get("type") or "").strip()
        if avi:
            return avi

        module_key = (payload.get("context") or {}).get("moduleKey", "")
        if module_key in _HEARTBEAT_MODULE_KEYS:
            return "heartbeat"

        return ""

    def normalize(self, forge_event_type: str, payload: dict[str, Any]) -> Optional[NormalizedEvent]:
        """Normalize a Forge event payload.

        Args:
            forge_event_type: Resolved event key (header alias, AVI, or ``heartbeat``).
            payload: Decoded JSON body from Forge.

        Returns:
            ``NormalizedEvent`` or ``None`` if the event type is unknown.
        """
        if not forge_event_type:
            forge_event_type = (payload.get("eventType") or payload.get("type") or "").strip()
        elif forge_event_type == "lifecycle":
            forge_event_type = (payload.get("eventType") or payload.get("type") or forge_event_type).strip()

        handler = _REGISTRY.get(forge_event_type)
        if handler is None:
            logger.debug("forge_event_unknown type=%s", forge_event_type)
            return None

        try:
            return handler(payload)
        except Exception as exc:
            logger.warning(
                "forge_normalize_error type=%s error=%s",
                forge_event_type,
                exc,
                exc_info=True,
            )
            return None

    @staticmethod
    def is_jira_event(forge_event_type: str) -> bool:
        """Return True if the event belongs to a Jira product trigger."""
        return forge_event_type.startswith(("jira:", "avi:jira:", "avi:jira-software:"))

    @staticmethod
    def is_confluence_event(forge_event_type: str) -> bool:
        """Return True if the event belongs to a Confluence product trigger."""
        return forge_event_type.startswith(("confluence:", "avi:confluence:"))

    @staticmethod
    def is_lifecycle_event(forge_event_type: str) -> bool:
        """Return True if the event is a Forge app lifecycle event."""
        return forge_event_type in _LIFECYCLE_AVIS or forge_event_type.startswith("avi:forge:")

    @staticmethod
    def is_heartbeat(forge_event_type: str) -> bool:
        """Return True if the event is a heartbeat."""
        return forge_event_type == "heartbeat"
