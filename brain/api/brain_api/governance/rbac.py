"""Cypher-level RBAC enforcement.

Governance-specific guards that inspect Cypher queries for tenant isolation.
For generic org-access enforcement, use ``brain_api.dependencies.auth.require_org_access``.
"""

from __future__ import annotations

import re

from brain_core.errors import TenantIsolationError

from brain_api.auth.jwt import JWTClaims

# Catches `org_id = $org_id`, `n.org_id = $org`, `WHERE org_id IN $orgs`.
_ORG_ID_PATTERN = re.compile(r"\borg_id\b\s*(?:=|IN)\s*\$\w*", re.IGNORECASE)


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


def enforce_org_id_admin_bypass(cypher: str, claims: JWTClaims) -> str:
    """Same as enforce_org_id but admin role can bypass."""
    if claims.role == "admin":
        return cypher
    return enforce_org_id(cypher)
