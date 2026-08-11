"""Cypher-level RBAC enforcement.

Governance-specific guards that inspect Cypher queries for tenant isolation.
For generic org-access enforcement, use ``brain_api.dependencies.auth.require_org_access``.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Sequence
from typing import Any

from brain_core.errors import TenantIsolationError

from fastapi import HTTPException, status

# Catches `org_id = $org_id`, `n.org_id = $org`, `WHERE org_id IN $orgs`.
_ORG_ID_PATTERN = re.compile(r"\borg_id\b\s*(?:=|IN)\s*\$\w*", re.IGNORECASE)

# Match the *last* RETURN keyword (Cypher RETURN appears once at end of a
# read query — the ``[\s\S]*`` is greedy so we land on the final occurrence
# even when sub-clauses contain WITH-style internal RETURNs).
_RETURN_RE = re.compile(r"([\s\S]*)\bRETURN\b", re.IGNORECASE)


def enforce_org_id(cypher: str) -> str:
    """Cypher gate. Raises if `org_id = $org_id` is missing.

    Read-only queries that intentionally span orgs (admin only) must call
    `enforce_org_id_admin_bypass(cypher, claims)` instead.
    """
    if not _ORG_ID_PATTERN.search(cypher):
        raise TenantIsolationError(
            "cypher missing required `org_id = $org_id` predicate; refusing to run."
        )
    return cypher


def enforce_org_id_admin_bypass(cypher: str, claims: Any) -> str:
    """Same as enforce_org_id but admin role can bypass."""
    if claims.role == "admin":
        return cypher
    return enforce_org_id(cypher)


def _flag_enabled() -> bool:
    """Read the ``BRAIN_REPO_RBAC_ENFORCE`` env flag (defaults true).

    Lives here (not in a shared flags module) because the Brain process
    has its own ``brain_api.config.Settings`` and we want a flag that is
    cheap to flip at deploy time without restarting the platform service.
    A False value relaxes Brain Cypher enforcement *only* — Platform
    middleware still gates the request, so flipping this off cannot widen
    access (defense in depth).
    """
    raw = os.getenv("BRAIN_REPO_RBAC_ENFORCE", "true").strip().lower()
    return raw in ("1", "true", "yes", "on")


def _normalize_allowed(repos: Iterable[Any] | None) -> list[str]:
    if not repos:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in repos:
        if raw is None:
            continue
        canonical = str(raw).strip()
        if not canonical:
            continue
        if canonical in seen:
            continue
        seen.add(canonical)
        out.append(canonical)
    return out


def repo_scope_active(claims: Any | None) -> bool:
    """Whether per-repo scoping should be applied for these claims.

    Returns ``False`` (skip scoping) when:

    * Flag ``BRAIN_REPO_RBAC_ENFORCE`` is off.
    * Caller role is admin / service.
    * ``repo_access_mode`` is missing or ``"all"``.
    * ``repo_access_mode`` is missing or ``"all"``.
    """
    if claims is None:
        return False
    if not _flag_enabled():
        return False
    if claims.role in ("admin", "service", "system"):
        return False
    mode = (claims.repo_access_mode or "all").lower()
    if mode != "allowlist":
        return False
    return True


def require_repo_access(claims: Any | None, repo: str | None) -> None:
    """Raise 403 when a repo-scoped context asks for an off-scope repo."""
    if not repo or not repo_scope_active(claims):
        return
    allowed = {str(r).lower() for r in getattr(claims, "repo_scopes", []) or []}
    if str(repo).lower() in allowed:
        return
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        f"access context repo_scopes does not permit access to repo {repo}",
    )


def enforce_repo_scope(
    cypher: str,
    allowed_repos: Sequence[str] | None,
    *,
    node_alias: str = "n",
    param_name: str = "allowed_repos",
) -> tuple[str, dict[str, Any]]:
    """Inject ``AND <alias>.repo IN $allowed_repos`` before the RETURN clause.

    Returns the rewritten cypher and a dict of params to merge into the
    final ``run_read`` call. When ``allowed_repos`` is empty / None or the
    cypher already references ``allowed_repos`` the original query is
    returned unchanged — the caller is responsible for skipping the
    injection when scoping is not active (see :func:`repo_scope_active`).

    The injected predicate is repository-agnostic: it matches both the
    ``repo`` and ``repo_name`` payload keys so we don't have to know
    which extractor produced the atom::

        AND (n.repo IN $allowed_repos OR n.repo_name IN $allowed_repos)

    Cypher that does not contain a ``RETURN`` clause (e.g. a CALL-only
    write) is returned unchanged — write paths are gated upstream and
    don't return rows, so the allowlist injection would be a no-op.
    """
    allowed = _normalize_allowed(allowed_repos)
    if f"${param_name}" in cypher:
        # Caller already wired the parameter — assume they know what they
        # are doing and just merge the params.
        return cypher, {param_name: allowed}
    match = _RETURN_RE.match(cypher)
    if not match:
        return cypher, {}
    prefix = match.group(1).rstrip()
    rest = cypher[match.end(1):]
    # Inject as a parenthesised conjunction; rely on the existing WHERE
    # already having ``WHERE`` somewhere upstream (callers must keep this
    # invariant — see the per-route audit in §4.4 of the plan).
    predicate = (
        f" AND ({node_alias}.repo IN ${param_name} "
        f"OR {node_alias}.repo_name IN ${param_name})"
    )
    rewritten = f"{prefix}{predicate} {rest}"
    return rewritten, {param_name: allowed}


def maybe_enforce_repo_scope(
    cypher: str,
    claims: Any | None,
    *,
    node_alias: str = "n",
    param_name: str = "allowed_repos",
) -> tuple[str, dict[str, Any]]:
    """Convenience wrapper: only enforce when :func:`repo_scope_active`."""
    if not repo_scope_active(claims):
        return cypher, {}
    return enforce_repo_scope(
        cypher,
        list(claims.repo_scopes or []),
        node_alias=node_alias,
        param_name=param_name,
    )


def _allowed_channels(claims: Any) -> list[str]:
    return _normalize_allowed(getattr(claims, "channel_scopes", None))


def channel_scope_active(claims: Any | None) -> bool:
    """Whether Slack-derived atoms should be constrained to channel scopes."""
    if claims is None:
        return False
    if not _flag_enabled():
        return False
    if getattr(claims, "role", None) in ("admin", "service", "system"):
        return False
    mode = (getattr(claims, "channel_access_mode", None) or "all").lower()
    return mode == "allowlist"


def enforce_channel_scope(
    cypher: str,
    allowed_channels: Sequence[str] | None,
    *,
    node_alias: str = "n",
    param_name: str = "allowed_channels",
) -> tuple[str, dict[str, Any]]:
    """Inject Slack channel allowlist filtering before the RETURN clause."""
    allowed = _normalize_allowed(allowed_channels)
    if f"${param_name}" in cypher:
        return cypher, {param_name: allowed}
    match = _RETURN_RE.match(cypher)
    if not match:
        return cypher, {}
    prefix = match.group(1).rstrip()
    rest = cypher[match.end(1):]
    predicate = (
        f" AND (coalesce({node_alias}.source_system, '') <> 'slack' "
        f"OR {node_alias}.channel_id IN ${param_name} "
        f"OR {node_alias}.slack_channel_id IN ${param_name})"
    )
    rewritten = f"{prefix}{predicate} {rest}"
    return rewritten, {param_name: allowed}


def maybe_enforce_channel_scope(
    cypher: str,
    claims: Any | None,
    *,
    node_alias: str = "n",
    param_name: str = "allowed_channels",
) -> tuple[str, dict[str, Any]]:
    if not channel_scope_active(claims):
        return cypher, {}
    return enforce_channel_scope(
        cypher,
        _allowed_channels(claims),
        node_alias=node_alias,
        param_name=param_name,
    )
