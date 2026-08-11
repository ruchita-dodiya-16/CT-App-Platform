"""Unit tests for Repo RBAC plumbing (Plan §4.4 / Phase H).

Covers:

* ``OrganizationService.user_can_access_repo`` — admin bypass, legacy
  no-ACL fallthrough, and explicit allowlist enforcement.
* ``brain_api.dependencies.auth.require_repo_access`` — 403 on off-scope
  repos, no-op for admin / service tokens.
* ``brain_api.governance.rbac.enforce_repo_scope`` — Cypher rewrite
  injects the ``IN $allowed_repos`` predicate before RETURN, leaves
  write-only queries untouched.
* ``services.rbac.require_repo_access`` — Platform middleware refuses
  off-scope routes (path param), and admin-bypass mode lets the request
  through.

All tests run in-process; no Brain, no DB.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException


# ---------------------------------------------------------------------------
# Lightweight loader for the two Brain helper modules under test.
#
# ``brain_api/__init__.py`` triggers heavy imports (audit chain, embeddings,
# Neo4j client) that need the full Brain dev environment. Our helper-level
# tests only exercise pure functions in ``governance/rbac.py`` and
# ``dependencies/auth.py``, so we load those source files via importlib and
# register tiny package stubs so their internal relative imports resolve.
# ---------------------------------------------------------------------------


def _load_brain_module(submodule: str):
    """Load one ``brain_api.<submodule>`` module without the package init.

    We stub ``brain_core.errors`` so importing the helper does not trigger
    the heavy ``brain_core/__init__`` (which pulls in atoms, embeddings,
    Neo4j typings, etc.). The stub only exposes the single error class
    ``governance/rbac`` actually uses.
    """

    root = Path(__file__).resolve().parents[1] / "brain" / "api" / "brain_api"
    if "brain_core" not in sys.modules:
        core_pkg = types.ModuleType("brain_core")
        sys.modules["brain_core"] = core_pkg
    if "brain_core.errors" not in sys.modules:
        errs = types.ModuleType("brain_core.errors")

        class TenantIsolationError(Exception):
            ...

        errs.TenantIsolationError = TenantIsolationError  # type: ignore[attr-defined]
        sys.modules["brain_core.errors"] = errs
        sys.modules["brain_core"].errors = errs  # type: ignore[attr-defined]
    if "brain_api" not in sys.modules:
        pkg = types.ModuleType("brain_api")
        pkg.__path__ = [str(root)]  # type: ignore[attr-defined]
        sys.modules["brain_api"] = pkg
    parent_path = submodule.rsplit(".", 1)[0] if "." in submodule else None
    if parent_path:
        full_parent = f"brain_api.{parent_path}"
        if full_parent not in sys.modules:
            parent_pkg = types.ModuleType(full_parent)
            parent_pkg.__path__ = [str(root / parent_path)]  # type: ignore[attr-defined]
            sys.modules[full_parent] = parent_pkg
    file_path = root / Path(submodule.replace(".", "/")).with_suffix(".py")
    full_name = f"brain_api.{submodule}"
    if full_name in sys.modules:
        return sys.modules[full_name]
    spec = importlib.util.spec_from_file_location(full_name, str(file_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def brain_rbac():
    return _load_brain_module("governance.rbac")


@pytest.fixture(scope="module")
def brain_auth():
    # ``dependencies/auth.py`` imports ``brain_api.auth.jwt`` which needs
    # ``brain_api.config``. Both are pure pydantic models — load them
    # directly so the test stays standalone.
    _load_brain_module("config")
    _load_brain_module("auth.jwt")
    return _load_brain_module("dependencies.auth")

# ----------------------------------------------------------------------
# Brain-side helpers
# ----------------------------------------------------------------------


def _make_claims(**overrides):
    """Build a minimal JWTClaims-like object without going through pydantic.

    The Brain-side helpers only read ``role``, ``repo_access_mode``, and
    ``repo_scopes`` so a SimpleNamespace is sufficient and lets us avoid
    importing brain_api in environments where Brain settings are
    unavailable.
    """
    from types import SimpleNamespace

    base = {
        "sub": "u1",
        "org_id": 1,
        "role": "member",
        "repo_access_mode": "allowlist",
        "repo_scopes": ["acme/api"],
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_brain_require_repo_access_allows_member_in_scope(brain_auth):
    claims = _make_claims()
    brain_auth.require_repo_access(claims, "acme/api")
    brain_auth.require_repo_access(claims, "Acme/API")


def test_brain_require_repo_access_blocks_off_scope(brain_auth):
    claims = _make_claims()
    with pytest.raises(HTTPException) as exc:
        brain_auth.require_repo_access(claims, "acme/secret")
    assert exc.value.status_code == 403


def test_brain_require_repo_access_admin_bypass(brain_auth):
    brain_auth.require_repo_access(_make_claims(role="admin", repo_scopes=[]), "acme/secret")
    brain_auth.require_repo_access(_make_claims(role="service", repo_scopes=[]), "acme/secret")


def test_brain_require_repo_access_all_mode_skips(brain_auth):
    claims = _make_claims(repo_access_mode="all", repo_scopes=[])
    brain_auth.require_repo_access(claims, "acme/anything")


def test_brain_require_repo_access_missing_repo_skips(brain_auth):
    claims = _make_claims()
    brain_auth.require_repo_access(claims, None)
    brain_auth.require_repo_access(claims, "")


# ----------------------------------------------------------------------
# enforce_repo_scope — Cypher rewrite
# ----------------------------------------------------------------------


def test_enforce_repo_scope_injects_before_return(brain_rbac):
    cypher = "MATCH (n:ChangeAtom) WHERE n.org_id = $org_id RETURN n LIMIT 10"
    rewritten, params = brain_rbac.enforce_repo_scope(cypher, ["acme/api", "acme/web"])
    assert "$allowed_repos" in rewritten
    assert "n.repo IN $allowed_repos" in rewritten
    assert "n.repo_name IN $allowed_repos" in rewritten
    assert rewritten.index("$allowed_repos") < rewritten.index("RETURN")
    assert params == {"allowed_repos": ["acme/api", "acme/web"]}


def test_enforce_repo_scope_empty_allowed_is_passthrough(brain_rbac):
    cypher = "MATCH (n:ChangeAtom) RETURN n"
    rewritten, params = brain_rbac.enforce_repo_scope(cypher, [])
    assert rewritten == cypher
    assert params == {}


def test_enforce_repo_scope_write_only_query_passthrough(brain_rbac):
    """Cypher without RETURN (e.g. pure CREATE) is left alone."""
    cypher = "CREATE (n:Foo {org_id: 1})"
    rewritten, params = brain_rbac.enforce_repo_scope(cypher, ["acme/api"])
    assert rewritten == cypher
    assert params == {}


def test_enforce_repo_scope_alias_override(brain_rbac):
    cypher = "MATCH (c:ChangeAtom) WHERE c.org_id = $org_id RETURN c"
    rewritten, params = brain_rbac.enforce_repo_scope(
        cypher, ["acme/api"], node_alias="c"
    )
    assert "c.repo IN $allowed_repos" in rewritten
    assert "c.repo_name IN $allowed_repos" in rewritten
    assert params == {"allowed_repos": ["acme/api"]}


def test_enforce_repo_scope_dedupes_and_normalises(brain_rbac):
    _, params = brain_rbac.enforce_repo_scope(
        "MATCH (n) RETURN n",
        [" acme/api ", "acme/api", "", None, "acme/web"],
    )
    assert params == {"allowed_repos": ["acme/api", "acme/web"]}


def test_repo_scope_active_respects_flag(monkeypatch, brain_rbac):
    claims = _make_claims()
    monkeypatch.setenv("BRAIN_REPO_RBAC_ENFORCE", "true")
    assert brain_rbac.repo_scope_active(claims) is True
    monkeypatch.setenv("BRAIN_REPO_RBAC_ENFORCE", "false")
    assert brain_rbac.repo_scope_active(claims) is False


def test_repo_scope_active_skips_admin(monkeypatch, brain_rbac):
    monkeypatch.setenv("BRAIN_REPO_RBAC_ENFORCE", "true")
    assert brain_rbac.repo_scope_active(_make_claims(role="admin")) is False
    assert brain_rbac.repo_scope_active(_make_claims(role="service")) is False


def test_repo_scope_active_skips_all_mode(monkeypatch, brain_rbac):
    monkeypatch.setenv("BRAIN_REPO_RBAC_ENFORCE", "true")
    assert brain_rbac.repo_scope_active(_make_claims(repo_access_mode="all")) is False


# ----------------------------------------------------------------------
# OrganizationService.user_can_access_repo
# ----------------------------------------------------------------------


@pytest.fixture()
def org_service_with_stubs(monkeypatch):
    """Patch ``OrganizationService`` DB hooks so we can exercise the
    access-resolution branches without spinning up Postgres.

    Stubs out the SQLAlchemy engine init so the heavyweight ``database``
    package doesn't try to connect on import.
    """
    # Stub out psycopg + sqlalchemy.create_engine before letting the
    # module import. ``database.db`` runs ``create_engine`` at import
    # time which otherwise fails outside a real environment.
    fake_psycopg = types.ModuleType("psycopg")
    fake_psycopg.connect = lambda *a, **kw: None  # type: ignore[attr-defined]
    sys.modules.setdefault("psycopg", fake_psycopg)

    try:
        from services import organization_service as svc
    except Exception:
        pytest.skip("organization_service unavailable in this environment")
    return svc


class _FakeMember:
    def __init__(self, role: str):
        self.role = role


class _StubQuery:
    """Tiny chainable stand-in for SQLAlchemy ``Query`` used by
    ``user_can_access_repo``. Returns whatever the caller wires up."""

    def __init__(self, member: _FakeMember | None, acl_count: int):
        self._member = member
        self._acl_count = acl_count

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self._member

    def count(self):
        return self._acl_count


class _StubSession:
    def __init__(self, member: _FakeMember | None, acl_count: int):
        self._member = member
        self._acl_count = acl_count

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def query(self, model):
        return _StubQuery(self._member, self._acl_count)


def test_user_can_access_repo_admin_implicit_all(org_service_with_stubs):
    svc = org_service_with_stubs

    with patch.object(svc, "SessionLocal", lambda: _StubSession(_FakeMember("admin"), 0)):
        assert (
            svc.OrganizationService.user_can_access_repo(
                org_id=1, user_id=2, repo_name="anything"
            )
            is True
        )


def test_user_can_access_repo_legacy_no_acl_rows(org_service_with_stubs):
    svc = org_service_with_stubs

    with patch.object(svc, "SessionLocal", lambda: _StubSession(_FakeMember("member"), 0)):
        # Member with zero ACL rows preserves backwards compat → True.
        assert (
            svc.OrganizationService.user_can_access_repo(
                org_id=1, user_id=2, repo_name="anything"
            )
            is True
        )


def test_user_can_access_repo_member_with_allowlist(org_service_with_stubs, monkeypatch):
    svc = org_service_with_stubs

    monkeypatch.setattr(
        svc.OrganizationService,
        "list_user_repos",
        staticmethod(lambda org_id, user_id: [
            {"full_name": "acme/api", "repo_id": 1, "permission_level": "read"}
        ]),
    )
    with patch.object(svc, "SessionLocal", lambda: _StubSession(_FakeMember("member"), 1)):
        assert (
            svc.OrganizationService.user_can_access_repo(
                org_id=1, user_id=2, repo_name="acme/api"
            )
            is True
        )
        assert (
            svc.OrganizationService.user_can_access_repo(
                org_id=1, user_id=2, repo_name="acme/secret"
            )
            is False
        )


def test_user_can_access_repo_not_member(org_service_with_stubs):
    svc = org_service_with_stubs

    with patch.object(svc, "SessionLocal", lambda: _StubSession(None, 0)):
        assert (
            svc.OrganizationService.user_can_access_repo(
                org_id=1, user_id=99, repo_name="acme/api"
            )
            is False
        )


# ----------------------------------------------------------------------
# Platform-side require_repo_access middleware
# ----------------------------------------------------------------------


def _make_platform_app(user_dict: dict):
    """Spin up a tiny FastAPI app that exercises ``require_repo_access``.

    Overrides ``get_current_user`` via FastAPI's dependency_overrides so
    the middleware sees ``user_dict`` without touching the JWT / DB.

    Returns ``None`` when the platform side cannot be imported in the
    current environment (e.g. local sandbox without redis / psycopg);
    callers should ``pytest.skip`` in that case.
    """
    try:
        from fastapi import Depends, FastAPI

        from services.rbac import get_current_user, require_repo_access
    except Exception:
        return None

    app = FastAPI()

    @app.get("/v1/test/repos/{repo_name}")
    async def _route(repo_name: str, _user: dict = Depends(require_repo_access())):
        return {"ok": True, "repo": repo_name}

    app.dependency_overrides[get_current_user] = lambda: user_dict
    return app


def test_platform_require_repo_access_blocks_off_scope():
    from fastapi.testclient import TestClient

    app = _make_platform_app(
        {
            "id": 1,
            "is_active": True,
            "org_id": 1,
            "org_role": "member",
            "repo_access_mode": "allowlist",
            "repo_scopes": ["acme/api"],
        }
    )
    if app is None:
        pytest.skip("services.rbac not importable in this sandbox")
    client = TestClient(app)
    r_ok = client.get("/v1/test/repos/acme%2Fapi")
    assert r_ok.status_code == 200
    r_no = client.get("/v1/test/repos/acme%2Fsecret")
    assert r_no.status_code == 403


def test_platform_require_repo_access_all_mode_passes():
    from fastapi.testclient import TestClient

    app = _make_platform_app(
        {
            "id": 1,
            "is_active": True,
            "org_id": 1,
            "org_role": "owner",
            "repo_access_mode": "all",
            "repo_scopes": [],
        }
    )
    if app is None:
        pytest.skip("services.rbac not importable in this sandbox")
    client = TestClient(app)
    r = client.get("/v1/test/repos/anything")
    assert r.status_code == 200
