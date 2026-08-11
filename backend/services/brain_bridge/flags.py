"""Feature flags. Default off; flip per environment."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env_bool(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_str(name: str, default: str) -> str:
    return (os.getenv(name) or default).strip() or default


@dataclass(frozen=True)
class Flags:
    enabled: bool
    pr_analysis: bool
    ide_guidance: bool
    phase3: bool
    governance: bool
    slack: bool
    change_view: bool
    verify_agent: bool
    compliance: bool
    provenance: bool
    nl_query: bool
    autofix: bool
    # Repo RBAC: defaults true (defense in depth). Even with this off the
    # Platform-side ``require_repo_access`` middleware always enforces; this
    # flag only governs whether Brain Cypher also injects
    # ``AND n.repo IN $allowed_repos`` at query time.
    repo_rbac_enforce: bool
    ask: bool
    ask_default_strategy: str
    ask_rate_limit_per_min_per_org: int
    slack_backfill: bool
    slack_reactions: bool
    ticket_backfill: bool
    docs_backfill: bool
    proactive: bool
    proactive_threat_critical: bool
    proactive_incident_channel: bool
    proactive_change_blocked: bool
    proactive_ticket_p0: bool
    proactive_commitment_expiry: bool
    proactive_policy_updated: bool
    proactive_meeting_override: bool


def _load() -> Flags:
    base = _env_bool("BRAIN_ENABLED")
    ask_base = base and _env_bool("BRAIN_ASK_ENABLED")
    proactive_base = base and _env_bool("BRAIN_PROACTIVE")
    return Flags(
        enabled=base,
        pr_analysis=base and _env_bool("BRAIN_PR_ANALYSIS", "true"),
        ide_guidance=base and _env_bool("BRAIN_IDE_GUIDANCE", "true"),
        phase3=base and _env_bool("BRAIN_PHASE3", "true"),
        governance=base and _env_bool("BRAIN_GOVERNANCE", "true"),
        slack=base and _env_bool("BRAIN_SLACK", "true"),
        change_view=base and _env_bool("BRAIN_CHANGE_VIEW", "true"),
        verify_agent=base and _env_bool("BRAIN_VERIFY_AGENT", "true"),
        compliance=base and _env_bool("BRAIN_COMPLIANCE", "true"),
        provenance=base and _env_bool("BRAIN_PROVENANCE", "true"),
        nl_query=base and _env_bool("BRAIN_NL_QUERY", "true"),
        autofix=base and _env_bool("BRAIN_AUTOFIX"),
        repo_rbac_enforce=_env_bool("BRAIN_REPO_RBAC_ENFORCE", "true"),
        ask=ask_base,
        ask_default_strategy=_env_str("BRAIN_ASK_DEFAULT_STRATEGY", "auto"),
        ask_rate_limit_per_min_per_org=_env_int("BRAIN_ASK_RATE_LIMIT_PER_MIN_PER_ORG", 60),
        slack_backfill=base and _env_bool("BRAIN_SLACK_BACKFILL"),
        slack_reactions=base and _env_bool("BRAIN_SLACK_REACTIONS", "true"),
        ticket_backfill=base and _env_bool("BRAIN_TICKET_BACKFILL", "true"),
        docs_backfill=base and _env_bool("BRAIN_DOCS_BACKFILL", "true"),
        proactive=proactive_base,
        proactive_threat_critical=proactive_base and _env_bool("BRAIN_PROACTIVE_THREAT_CRITICAL", "true"),
        proactive_incident_channel=proactive_base and _env_bool("BRAIN_PROACTIVE_INCIDENT_CHANNEL", "true"),
        proactive_change_blocked=proactive_base and _env_bool("BRAIN_PROACTIVE_CHANGE_BLOCKED", "true"),
        proactive_ticket_p0=proactive_base and _env_bool("BRAIN_PROACTIVE_TICKET_P0", "true"),
        proactive_commitment_expiry=proactive_base and _env_bool("BRAIN_PROACTIVE_COMMITMENT_EXPIRY", "true"),
        proactive_policy_updated=proactive_base and _env_bool("BRAIN_PROACTIVE_POLICY_UPDATED", "true"),
        proactive_meeting_override=proactive_base and _env_bool("BRAIN_PROACTIVE_MEETING_OVERRIDE", "true"),
    )


flags = _load()
