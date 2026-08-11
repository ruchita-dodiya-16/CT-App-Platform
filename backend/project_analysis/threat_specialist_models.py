"""
Per-specialist model alias resolution for Stage 3 threat sub-agents.

Production defaults (PROJECT_ANALYSIS_PARITY_MODE=0):
  Sonnet (agent_reasoner): untrusted_input_flow, authorization_invariant, dangerous_capability
  Haiku  (agent_fast):     runtime_exposure, state_machine, ai_surface, integrity_boundary

Parity mode (PROJECT_ANALYSIS_PARITY_MODE=1):
  Mirrors old Claude Agent SDK assignment for the 5 specialists that existed in the old SDK.
  (integrity_boundary and dangerous_capability are excluded from parity agent registration
  elsewhere; this module only provides alias lookup for registered specialists.)

Env override:
  THREAT_SPECIALIST_MODEL_OVERRIDES=key=alias,key=alias
  e.g. THREAT_SPECIALIST_MODEL_OVERRIDES=runtime_exposure=agent_fast,state_machine=agent_fast
  Only agent_reasoner and agent_fast are accepted as alias values; invalid values log a
  warning and fall back to the mode default.

# TODO (future): Sonnet escalation
#   If a Haiku specialist emits severity in (critical, high) or needs_manual_review=True on
#   N+ findings for a file cluster, re-run that specialist only with agent_reasoner.
#   Requires a post-pass hook in threat_aggregation or supervisor Phase 3. Not implemented here.
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Final

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

THREAT_SPECIALIST_KEYS: Final[tuple[str, ...]] = (
    "untrusted_input_flow",
    "authorization_invariant",
    "dangerous_capability",
    "runtime_exposure",
    "state_machine",
    "ai_surface",
    "integrity_boundary",
)

ALLOWED_THREAT_SPECIALIST_ALIASES: Final[frozenset[str]] = frozenset(
    {"agent_reasoner", "agent_fast"}
)

# ---------------------------------------------------------------------------
# Default mappings
# ---------------------------------------------------------------------------

# Production: all 7 specialists active; 4 on Haiku to reduce cost.
_PRODUCTION_DEFAULTS: Final[dict[str, str]] = {
    "untrusted_input_flow":   "agent_reasoner",  # injection / taint reasoning
    "authorization_invariant": "agent_reasoner",  # AuthZ / IDOR
    "dangerous_capability":    "agent_reasoner",  # RCE / SSRF reachability
    "runtime_exposure":        "agent_fast",      # config / secrets scanning
    "state_machine":           "agent_fast",      # state-transition / TOCTOU patterns
    "ai_surface":              "agent_fast",      # AI-specific surface
    "integrity_boundary":      "agent_fast",      # boundary / tamper (new vs old SDK)
}

# Parity: mirrors old Claude Agent SDK assignment (only 5 specialists existed).
# integrity_boundary and dangerous_capability are NOT registered as agents in parity mode
# (that gate lives in create_agents.py), so their aliases here are never used in practice,
# but are provided for completeness / future-proofing.
_PARITY_DEFAULTS: Final[dict[str, str]] = {
    "untrusted_input_flow":   "agent_reasoner",
    "authorization_invariant": "agent_reasoner",
    "runtime_exposure":        "agent_fast",
    "state_machine":           "agent_fast",
    "ai_surface":              "agent_fast",
    # Not registered in parity mode; alias here is a safe fallback only:
    "integrity_boundary":      "agent_fast",
    "dangerous_capability":    "agent_reasoner",
}


# ---------------------------------------------------------------------------
# Env-override parsing
# ---------------------------------------------------------------------------

def parse_threat_specialist_model_overrides(raw: str) -> dict[str, str]:
    """Parse ``THREAT_SPECIALIST_MODEL_OVERRIDES`` into a key→alias mapping.

    Format: ``key=alias,key=alias`` (whitespace around delimiters is stripped).
    Only entries where both key and alias are non-empty strings are kept; the
    alias validation step happens in :func:`get_threat_specialist_model_alias`.
    """
    result: dict[str, str] = {}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            logger.warning(
                "THREAT_SPECIALIST_MODEL_OVERRIDES: ignoring malformed entry %r (expected key=alias)",
                part,
            )
            continue
        key, _, alias = part.partition("=")
        key = key.strip()
        alias = alias.strip()
        if key and alias:
            result[key] = alias
    return result


@lru_cache(maxsize=1)
def _cached_overrides() -> dict[str, str]:
    """Read and parse THREAT_SPECIALIST_MODEL_OVERRIDES once per process."""
    raw = os.getenv("THREAT_SPECIALIST_MODEL_OVERRIDES", "").strip()
    if not raw:
        return {}
    parsed = parse_threat_specialist_model_overrides(raw)
    if parsed:
        logger.info("THREAT_SPECIALIST_MODEL_OVERRIDES parsed: %s", parsed)
    return parsed


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_threat_specialist_model_alias(agent_key: str) -> str:
    """Return the resolved model alias for a threat specialist.

    Resolution order:
      1. Env override (``THREAT_SPECIALIST_MODEL_OVERRIDES``) if set for this key.
      2. Parity defaults when ``PROJECT_ANALYSIS_PARITY_MODE=1``.
      3. Production defaults otherwise.

    Invalid alias values (not in ALLOWED_THREAT_SPECIALIST_ALIASES) are logged
    as warnings and the base-default alias is used in their place.
    """
    _parity = os.getenv("PROJECT_ANALYSIS_PARITY_MODE", "0").strip().lower() in ("1", "true", "yes")
    base_map = _PARITY_DEFAULTS if _parity else _PRODUCTION_DEFAULTS
    base_alias = base_map.get(agent_key, "agent_reasoner")

    overrides = _cached_overrides()
    if agent_key in overrides:
        candidate = overrides[agent_key]
        if candidate not in ALLOWED_THREAT_SPECIALIST_ALIASES:
            logger.warning(
                "THREAT_SPECIALIST_MODEL_OVERRIDES: invalid alias %r for key %r "
                "(allowed: %s) — using default %r",
                candidate,
                agent_key,
                sorted(ALLOWED_THREAT_SPECIALIST_ALIASES),
                base_alias,
            )
            return base_alias
        return candidate

    return base_alias


def get_threat_specialist_model_map() -> dict[str, str]:
    """Return the fully-resolved alias for every specialist key.

    Useful for diagnostic logging at pipeline startup and in tests.
    """
    return {key: get_threat_specialist_model_alias(key) for key in THREAT_SPECIALIST_KEYS}
