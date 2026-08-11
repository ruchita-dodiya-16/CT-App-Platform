"""
PostHog product analytics wrapper.

Conditional initialization: only active when POSTHOG_API_KEY is set.
Events are sent asynchronously via PostHog's internal threading.

Standardized event naming: ``{domain}.{action}``
(e.g., ``workflow.started``, ``user.signup``).
"""

from __future__ import annotations

import logging
from typing import Any

from core.config import get_settings
from observability.context import get_context_dict

logger = logging.getLogger(__name__)

_client = None
_initialized = False


def setup_posthog() -> None:
    global _client, _initialized
    if _initialized:
        return

    settings = get_settings()
    if not settings.POSTHOG_ENABLED:
        logger.info("PostHog analytics disabled")
        _initialized = True
        return

    api_key = settings.POSTHOG_API_KEY
    if not api_key:
        logger.info("POSTHOG_API_KEY not set, PostHog analytics disabled")
        _initialized = True
        return

    try:
        from posthog import Posthog

        host = settings.POSTHOG_HOST
        _client = Posthog(api_key, host=host)
        _initialized = True
        logger.info("PostHog initialized (host=%s)", host)
    except ImportError:
        logger.warning("posthog package not installed, PostHog analytics disabled")
        _initialized = True
    except Exception as exc:
        logger.warning("Failed to initialize PostHog: %s", exc)
        _initialized = True


def track_event(
    event_name: str,
    properties: dict[str, Any] | None = None,
    distinct_id: str | None = None,
    *,
    groups: dict[str, str] | None = None,
) -> None:
    """
    Track a product analytics event.

    Keep to *business-meaningful transitions* only — signups, org created,
    workflow started/completed, subscription changed. Do NOT send technical
    telemetry here; that belongs in OTEL spans + Sentry.

    Args:
        event_name: Standardized name, e.g. ``workflow.started``,
            ``user.signup``.
        properties: Additional event properties.
        distinct_id: Override for user identifier. Falls back to
            ``user_id`` from context.
        groups: PostHog group overrides; org group is auto-populated
            from context.

    Performance: early-returns when PostHog is disabled so callers pay zero
    overhead for dict construction on the hot path.
    """
    if _client is None:
        return

    try:
        settings = get_settings()
        ctx = get_context_dict()
        uid = distinct_id or ctx.get("user_id") or ctx.get("user_email") or "anonymous"
        org_id = ctx.get("org_id")
        session_id = ctx.get("session_id")
        request_id = ctx.get("request_id")

        merged_props: dict[str, Any] = {
            **(properties or {}),
            # Tag every backend event with the deployment environment so
            # PostHog queries can filter to a single env (demo vs production)
            # even though both share the same PostHog project.
            "ct.environment": settings.SENTRY_ENVIRONMENT,
        }

        # --- Observability correlation properties ---
        # These let you search PostHog events by Logfire trace or Sentry request,
        # and jump directly from a PostHog event to the corresponding trace/error.

        # $session_id links this event to the PostHog session replay.
        # The frontend sends posthog.get_session_id() as X-Session-ID, which the
        # middleware stores in context as session_id — so they match exactly.
        if session_id:
            merged_props.setdefault("$session_id", session_id)

        # ct.request_id — correlates with Sentry error tags on the same request.
        if request_id:
            merged_props.setdefault("ct.request_id", request_id)

        # ct.trace_id — links to the Logfire trace for the current request/task.
        # Extracted from the live OTEL span so it always matches Logfire.
        try:
            from opentelemetry import trace as otel_trace

            span = otel_trace.get_current_span()
            span_ctx = span.get_span_context() if span else None
            if span_ctx and span_ctx.is_valid:
                merged_props.setdefault("ct.trace_id", format(span_ctx.trace_id, "032x"))
        except Exception:
            pass

        # Merge caller-supplied groups with auto-populated org group
        final_groups: dict[str, str] = {}
        if org_id:
            final_groups["organization"] = str(org_id)
        if groups:
            final_groups.update(groups)

        _client.capture(
            distinct_id=uid,
            event=event_name,
            properties=merged_props,
            groups=final_groups if final_groups else None,
        )
    except Exception as exc:
        logger.debug("PostHog capture failed: %s", exc)


def shutdown_posthog() -> None:
    """Flush and shut down the PostHog client."""
    if _client is not None:
        try:
            _client.shutdown()
        except Exception:
            pass
