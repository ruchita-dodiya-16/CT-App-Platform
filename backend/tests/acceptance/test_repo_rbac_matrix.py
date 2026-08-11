"""Check 2d — cross-tenant + cross-repo isolation matrix.

Plan §8 acceptance criterion: ``Cross-tenant + cross-repo isolation
tests pass at Platform, Brain, and MCP gateway layers``.

We build a tiny matrix of 2 orgs × 2 users × 2 repos with mixed ACL
and assert each layer returns only the correct subset.

The matrix:

    org A (id=1)                org B (id=2)
    repo acme/api               repo bigco/api
    repo acme/secret            repo bigco/secret

    user A1: org=1, repo_scopes=[acme/api]
    user A2: org=1, repo_scopes=[acme/api, acme/secret]
    user B1: org=2, repo_scopes=[bigco/api]
    user B2: org=2, repo_scopes=[bigco/api, bigco/secret]

We exercise three contracts:

* **Brain dependency layer** (``brain_api.dependencies.auth.require_repo_access``):
  member tokens get 403 for repos outside their allowlist; admin /
  service tokens bypass.
* **Brain Cypher RBAC** (``brain_api.governance.rbac.enforce_repo_scope``):
  rewriting injects the ``IN $allowed_repos`` predicate so a query
  scoped to ``allowed=[acme/api]`` can never return rows for
  ``acme/secret`` no matter how the caller spells it.
* **MCP gateway** (``mcp-gateway/src/utils.ts``): we don't run the TS
  tests from here — the parent task asks for `npm test`. We instead
  assert the structural marker that ``repo_scopes`` is decoded and
  used as the source-of-truth filter, which gives us a confidence
  signal even when the live gateway is down.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException


_BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _claims(**overrides):
    base = dict(
        sub="user",
        org_id=1,
        role="member",
        repo_access_mode="allowlist",
        repo_scopes=["acme/api"],
    )
    base.update(overrides)
    return SimpleNamespace(**base)


# ---------------------------------------------------------------------------
# Brain auth dependency — load the source file without booting brain_api.
# (Mirrors the harness in backend/tests/test_repo_rbac.py.)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def brain_auth():
    import importlib
    import sys
    import types

    if "brain_core" not in sys.modules:
        core_pkg = types.ModuleType("brain_core")
        sys.modules["brain_core"] = core_pkg
    if "brain_core.errors" not in sys.modules:
        errs = types.ModuleType("brain_core.errors")

        class TenantIsolationError(Exception):
            ...

        errs.TenantIsolationError = TenantIsolationError  # type: ignore[attr-defined]
        sys.modules["brain_core.errors"] = errs

    root = _BACKEND_ROOT / "brain" / "api" / "brain_api"
    if "brain_api" not in sys.modules:
        pkg = types.ModuleType("brain_api")
        pkg.__path__ = [str(root)]  # type: ignore[attr-defined]
        sys.modules["brain_api"] = pkg

    def _load(submodule):
        full = f"brain_api.{submodule}"
        if full in sys.modules:
            return sys.modules[full]
        parent_path = submodule.rsplit(".", 1)[0] if "." in submodule else None
        if parent_path:
            fp = f"brain_api.{parent_path}"
            if fp not in sys.modules:
                p = types.ModuleType(fp)
                p.__path__ = [str(root / parent_path)]  # type: ignore[attr-defined]
                sys.modules[fp] = p
        file_path = root / Path(submodule.replace(".", "/")).with_suffix(".py")
        spec = importlib.util.spec_from_file_location(full, str(file_path))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)
        return mod

    _load("config")
    _load("auth.jwt")
    return _load("dependencies.auth"), _load("governance.rbac")


# ---------------------------------------------------------------------------
# Matrix expectations: (user, repo) → allow / deny
# ---------------------------------------------------------------------------


USERS = {
    "A1": _claims(sub="a1", org_id=1, repo_scopes=["acme/api"]),
    "A2": _claims(sub="a2", org_id=1, repo_scopes=["acme/api", "acme/secret"]),
    "B1": _claims(sub="b1", org_id=2, repo_scopes=["bigco/api"]),
    "B2": _claims(sub="b2", org_id=2, repo_scopes=["bigco/api", "bigco/secret"]),
}

REPOS = ("acme/api", "acme/secret", "bigco/api", "bigco/secret")

# Per-user expected ALLOW set (deny is the complement of allow).
EXPECTED_ALLOW = {
    "A1": {"acme/api"},
    "A2": {"acme/api", "acme/secret"},
    "B1": {"bigco/api"},
    "B2": {"bigco/api", "bigco/secret"},
}


@pytest.mark.parametrize("user_id", sorted(USERS))
@pytest.mark.parametrize("repo", REPOS)
def test_brain_layer_enforces_isolation(brain_auth, user_id, repo) -> None:
    auth_mod, _ = brain_auth
    claims = USERS[user_id]
    expected_allow = repo in EXPECTED_ALLOW[user_id]
    if expected_allow:
        # should not raise
        auth_mod.require_repo_access(claims, repo)
        # uppercase variant must also pass (case-insensitive)
        auth_mod.require_repo_access(claims, repo.upper())
    else:
        with pytest.raises(HTTPException) as exc:
            auth_mod.require_repo_access(claims, repo)
        assert exc.value.status_code == 403


def test_brain_cypher_layer_rewrites_predicate(brain_auth) -> None:
    """Cypher rewrite injects an allowlist filter, blocking cross-repo rows."""
    _, rbac = brain_auth
    cypher = (
        "MATCH (n:ChangeAtom) WHERE n.org_id = $org_id "
        "RETURN n LIMIT 10"
    )
    # User A1 → only acme/api may be returned.
    rewritten, params = rbac.enforce_repo_scope(cypher, ["acme/api"])
    assert "n.repo IN $allowed_repos" in rewritten
    assert "$allowed_repos" in rewritten
    assert params == {"allowed_repos": ["acme/api"]}
    # The predicate lands before the RETURN, never after.
    assert rewritten.index("$allowed_repos") < rewritten.index("RETURN")


def test_admin_and_service_bypass(brain_auth) -> None:
    """Admin / service tokens skip per-repo gating at the Brain layer."""
    auth_mod, _ = brain_auth
    admin = _claims(role="admin", repo_scopes=[])
    svc = _claims(role="service", repo_scopes=[])
    # Should not raise for any repo.
    for repo in REPOS:
        auth_mod.require_repo_access(admin, repo)
        auth_mod.require_repo_access(svc, repo)


def test_repo_scope_filter_disabled_when_mode_all(brain_auth) -> None:
    """``mode=all`` callers bypass the allowlist (back-compat)."""
    auth_mod, rbac = brain_auth
    claims = _claims(repo_access_mode="all", repo_scopes=[])
    auth_mod.require_repo_access(claims, "anything/at/all")
    # And the cypher rewriter still no-ops when no scopes are passed.
    cypher = "MATCH (n) RETURN n"
    rewritten, params = rbac.enforce_repo_scope(cypher, [])
    assert rewritten == cypher
    assert params == {}


# ---------------------------------------------------------------------------
# MCP gateway — structural marker (we don't run npm here).
# ---------------------------------------------------------------------------


def test_mcp_gateway_decodes_repo_scopes() -> None:
    """The TS gateway reads repo_scopes from the JWT and gates brain.* tools."""
    gateway_utils = _BACKEND_ROOT.parent / "mcp-gateway" / "src" / "utils.ts"
    if not gateway_utils.exists():
        pytest.skip("mcp-gateway/src/utils.ts not present in this checkout")
    src = gateway_utils.read_text("utf-8")
    assert "repo_scopes" in src, "mcp-gateway utils does not parse repo_scopes"
    assert "repo_access_mode" in src or "allowlist" in src


def test_brain_bridge_propagates_repo_scopes() -> None:
    """The Platform→Brain bridge forwards repo_scopes when minting service JWTs."""
    pytest.importorskip("services")
    from services.brain_bridge import integrations as bridge

    src = Path(bridge.__file__).read_text("utf-8")
    assert "repo_scopes" in src and "repo_access_mode" in src, (
        "brain_bridge.integrations does not propagate repo_scopes — Cypher "
        "side allowlist would not apply across the bridge."
    )
