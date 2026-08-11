"""Brain-driven proactive notifications (plan §4.6).

A tiny rules engine that listens for atom-change events surfaced by
Brain and posts to Slack via the existing ChatIntegrationService. All
triggers are gated by per-trigger feature flags so we can roll them
out one at a time.
"""

from services.notifications.brain_proactive import (
    BrainProactiveRouter,
    handle_atom_change,
)

__all__ = ["BrainProactiveRouter", "handle_atom_change"]
