"""Lightweight admin kill-switch for governance.

Replaces the static regex PolicyEngine with a minimal blocklist that only
handles emergency admin overrides (hard BLOCK).  All nuanced policy
decisions are routed through the AI agent.

The blocklist checks two things:
1. Organization-level blocked commands/patterns stored in GovernanceConfig
2. A small set of universally dangerous patterns (e.g., rm -rf /)
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from api.v1.schemas.governance import HookVerdict
from database.models.governance_models import AgentTrace
from services.governance.data_manager import GovernanceDataManager as Mgr

MAX_PATTERN_LENGTH = 500


def _is_safe_pattern(pattern: str) -> bool:
    if len(pattern) > MAX_PATTERN_LENGTH:
        return False
    if re.search(r"[+*]\)?[+*]", pattern):
        return False
    try:
        re.compile(pattern)
        return True
    except re.error:
        return False


logger = logging.getLogger(__name__)

UNIVERSAL_BLOCKLIST = [
    r"rm\s+-rf\s+/(?:\s|$)",
    r":(){ :\|:& };:",
    r"dd\s+if=/dev/(?:zero|random)\s+of=/dev/sd",
    r"mkfs\.\w+\s+/dev/sd",
    r"chmod\s+-R\s+777\s+/",
]


@dataclass
class BlocklistMatch:
    pattern: str
    source: str
    message: str


class AdminBlocklist:
    """Emergency admin kill-switch — blocks only hard-forbidden patterns.

    Unlike the old PolicyEngine, this does NOT evaluate policy severity,
    warn vs enforce modes, or regex rule matching across all policies.
    It only checks against:
    1. Universal safety patterns (always active)
    2. Organization admin-defined blocklist patterns from GovernanceConfig
    """

    @staticmethod
    def check(
        *,
        db: Session,
        org_id: int,
        event_type: str,
        payload: Dict[str, Any],
        user_id: Optional[int],
    ) -> Tuple[HookVerdict, List[BlocklistMatch], AgentTrace]:
        command = str(payload.get("command", ""))
        file_path = str(payload.get("file_path", ""))
        check_text = f"{command} {file_path}"

        matches: List[BlocklistMatch] = []

        for pattern in UNIVERSAL_BLOCKLIST:
            try:
                if re.search(pattern, check_text, re.IGNORECASE):
                    matches.append(
                        BlocklistMatch(
                            pattern=pattern,
                            source="universal",
                            message="Blocked by universal safety rule",
                        )
                    )
            except re.error:
                continue

        gov_config = Mgr.get_governance_config(db, org_id)
        if gov_config:
            org_blocklist = []
            config_data = gov_config.config if hasattr(gov_config, "config") else {}
            if isinstance(config_data, dict):
                org_blocklist = config_data.get("admin_blocklist", [])

            for entry in org_blocklist:
                if isinstance(entry, str):
                    pattern, msg = entry, f"Blocked by admin rule: {entry}"
                elif isinstance(entry, dict):
                    pattern = entry.get("pattern", "")
                    msg = entry.get("message", f"Blocked by admin rule: {pattern}")
                else:
                    continue
                if not pattern:
                    continue
                if not _is_safe_pattern(pattern):
                    logger.warning("Skipping unsafe admin blocklist regex: %s", pattern)
                    continue
                try:
                    if re.search(pattern, check_text, re.IGNORECASE):
                        matches.append(
                            BlocklistMatch(
                                pattern=pattern,
                                source="admin",
                                message=msg,
                            )
                        )
                except re.error:
                    logger.warning("Invalid admin blocklist regex: %s", pattern)
                    continue

        verdict = HookVerdict.BLOCK if matches else HookVerdict.ALLOW

        trace = AgentTrace(
            org_id=org_id,
            user_id=user_id,
            event_type=event_type,
            agent_name=payload.get("agent_name"),
            ide_source=payload.get("ide_source"),
            repo_name=payload.get("repo_name"),
            branch_name=payload.get("branch_name"),
            commit_sha=payload.get("commit_sha"),
            working_directory=payload.get("working_directory"),
            user_email=payload.get("user_email"),
            payload_summary={k: payload.get(k) for k in ("command", "file_path") if k in payload},
            verdict=verdict.value,
            reason="; ".join(m.message for m in matches[:3]) or None,
        )
        db.add(trace)
        db.flush()

        return verdict, matches, trace
