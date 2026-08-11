"""
Correlator — joins Sentry issues with PostHog sessions and Logfire traces.

Matches on ``ct.session_id`` (Sentry issue tag -> PostHog session) and
``ct.trace_id`` (Sentry issue tag -> Logfire trace deep-link).

Each correlated issue gets:
  - A PostHog session replay URL (one-click to the user session)
  - A Logfire trace URL (one-click to the full span tree)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from reporting.sources.logfire_source import (
    trace_link as logfire_trace_link,
)
from reporting.sources.posthog_source import PostHogMetrics
from reporting.sources.sentry_source import (
    SentryIssue,
    SentryMetrics,
)

logger = logging.getLogger(__name__)

_POSTHOG_REPLAY_BASE = "https://app.posthog.com/replay"


@dataclass
class CorrelatedIssue:
    sentry_issue: SentryIssue
    posthog_session_url: Optional[str]
    logfire_trace_url: Optional[str] = None


def build_correlations(
    sentry: SentryMetrics,
    posthog: PostHogMetrics,
    max_items: int = 5,
) -> list[CorrelatedIssue]:
    """Return top-N Sentry issues enriched with PostHog + Logfire URLs.

    Matching strategy:
    1. ``ct.session_id`` tag -> PostHog session replay.
    2. ``ct.trace_id`` tag -> Logfire trace deep-link.

    Sorted by Sentry issue count DESC, capped at ``max_items``.
    """
    posthog_session_set = set(posthog.session_ids)

    correlations: list[CorrelatedIssue] = []
    for issue in sorted(
        sentry.top_issues,
        key=lambda i: i.count,
        reverse=True,
    ):
        session_url: Optional[str] = None
        if issue.session_id and issue.session_id in posthog_session_set:
            session_url = f"{_POSTHOG_REPLAY_BASE}?filters=%7B%22session_id%22%3A%22{issue.session_id}%22%7D"

        lf_url: Optional[str] = None
        if issue.trace_id:
            lf_url = logfire_trace_link(issue.trace_id)

        correlations.append(
            CorrelatedIssue(
                sentry_issue=issue,
                posthog_session_url=session_url,
                logfire_trace_url=lf_url,
            )
        )
        if len(correlations) >= max_items:
            break

    linked_session = sum(1 for c in correlations if c.posthog_session_url)
    linked_trace = sum(1 for c in correlations if c.logfire_trace_url)
    logger.debug(
        "correlator: %d issues, %d PostHog links, %d Logfire links",
        len(correlations),
        linked_session,
        linked_trace,
    )
    return correlations
