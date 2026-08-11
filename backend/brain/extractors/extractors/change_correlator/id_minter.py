"""ULID minter scoped to org_id; collision guard via Neo4j unique constraint."""

from __future__ import annotations

import hashlib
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


def deterministic_change_id(
    *,
    org_id: int,
    repo_full_name: str | None,
    pr_number: int | None = None,
    head_sha: str | None = None,
    branch: str | None = None,
) -> str | None:
    """Return a stable change id for replayed SCM events.

    Priority intentionally mirrors the platform bridge:
    1. PR identity: ``(org_id, repo_full_name, pr_number)``
    2. Commit identity: ``(org_id, repo_full_name, head_sha)``
    3. Branch identity: ``(org_id, repo_full_name, branch)``
    """
    repo = (repo_full_name or "").strip().lower()
    if not repo:
        return None

    prefix = "chg_pr"
    base_parts = [f"org:{org_id}", f"repo:{repo}"]
    if pr_number is not None:
        base_parts.append(f"pr:{pr_number}")
    elif head_sha:
        prefix = "chg_commit"
        base_parts.append(f"sha:{head_sha.strip().lower()}")
    elif branch:
        prefix = "chg_branch"
        base_parts.append(f"branch:{branch.strip()}")
    else:
        return None

    digest = hashlib.sha256("|".join(base_parts).encode("utf-8")).hexdigest()[:20]
    return f"{prefix}_{digest}"


def is_change_id(s: str | None) -> bool:
    if not s or not s.startswith("chg_"):
        return False
    tail = s[4:]
    if len(tail) == 26 and re.fullmatch(
        r"[0-9A-HJKMNP-TV-Z]{26}", tail, flags=re.IGNORECASE
    ):
        return True
    return bool(re.fullmatch(r"[A-Za-z0-9_]{4,64}", tail))
