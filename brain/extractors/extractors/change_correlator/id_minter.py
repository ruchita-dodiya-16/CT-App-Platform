"""ULID minter scoped to org_id; collision guard via Neo4j unique constraint."""

from __future__ import annotations

import re

from ulid import ULID

# Crockford ULID tail (26) or short demo / test ids (e.g. ``chg_8a2f``).
CHANGE_ID_TOKEN_RE = re.compile(r"\b(chg_[A-Za-z0-9_]{4,64})\b", re.IGNORECASE)
CHANGE_ID_HTML_RE = re.compile(
    r"<!--\s*change-id\s*:\s*(chg_[A-Za-z0-9_]{4,64})\s*-->", re.IGNORECASE
)
CHANGE_ID_TRAILER_RE = re.compile(
    r"^Change-Id:\s*(chg_[A-Za-z0-9_]{4,64})\s*$", re.IGNORECASE | re.MULTILINE
)


def mint_change_id() -> str:
    """Returns `chg_<ulid>` — greppable across PRs, branches, Slack."""
    return f"chg_{ULID()}"


def is_change_id(s: str | None) -> bool:
    if not s or not s.startswith("chg_"):
        return False
    tail = s[4:]
    if len(tail) == 26 and re.fullmatch(
        r"[0-9A-HJKMNP-TV-Z]{26}", tail, flags=re.IGNORECASE
    ):
        return True
    return bool(re.fullmatch(r"[A-Za-z0-9_]{4,64}", tail))
