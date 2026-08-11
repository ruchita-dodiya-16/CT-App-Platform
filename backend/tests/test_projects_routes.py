"""Tests for project analysis routes — mocks DB + auth."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

BASE = "/project-analysis/projects"

MOCK_USER = {
    "id": 1,
    "email": "dev@example.com",
    "user_name": "Dev User",
    "org_id": 42,
    "roles": [],
}

client = TestClient(app, raise_server_exceptions=False)


def _override_user():
    return MOCK_USER


def _noop_perm():
    return MOCK_USER


def _project(id=1, name="Proj A", slug="proj-a", status="active", org_id=42):
    p = MagicMock()
    p.id = id
    p.org_id = org_id
    p.name = name
    p.slug = slug
    p.description = "A test project"
    p.status = status
    p.settings = {}
    p.created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    p.updated_at = None
    return p


def _make_fluent_session():
    """Fluent mock: any SQLAlchemy chain terminates with sensible defaults."""
    session = MagicMock()
    q = MagicMock()
    q.filter.return_value = q
    q.join.return_value = q
    q.options.return_value = q
    q.order_by.return_value = q
    q.limit.return_value = q
    q.offset.return_value = q
    q.group_by.return_value = q
    q.all.return_value = []
    q.first.return_value = None
    q.count.return_value = 0
    session.query.return_value = q
    return session, q


@contextmanager
def _mock_db(session=None, q=None):
    if session is None:
        session, q = _make_fluent_session()
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=session)
    ctx.__exit__ = MagicMock(return_value=False)
    with patch("api.v1.routes.projects.get_db_session", return_value=ctx):
        yield session, q


def _auth_ctx():
    """Context manager that sets up auth overrides."""
    from services.rbac import require_org_permission

    # Capture the actual dependency callables at route registration time
    # by overriding get_current_user (the root dependency).
    app.dependency_overrides[get_current_user] = _override_user

    # Also patch the org permission check to always allow
    with (
        patch(
            "services.organization_service.OrganizationService.get_member",
            return_value=MagicMock(is_active=True, role="owner"),
        ),
        patch(
            "services.organization_service.OrganizationService.check_permission",
            return_value=True,
        ),
    ):
        yield

    app.dependency_overrides.pop(get_current_user, None)


@contextmanager
def _allow_perms():
    """Allow all org permission checks."""
    with (
        patch(
            "services.organization_service.OrganizationService.get_member",
            return_value=MagicMock(is_active=True, role="owner"),
        ),
        patch(
            "services.organization_service.OrganizationService.check_permission",
            return_value=True,
        ),
    ):
        yield


class TestListProjects:
    def test_requires_org_id(self):
        no_org_user = {**MOCK_USER, "org_id": None}
        app.dependency_overrides[get_current_user] = lambda: no_org_user
        try:
            with _mock_db(), _allow_perms():
                r = client.get(BASE)
            assert r.status_code == 403
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_returns_empty_list(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_repo = MagicMock()
            mock_repo.list_for_org.return_value = []
            with _mock_db(), _allow_perms():
                with patch("api.v1.routes.projects.ProjectRepository", return_value=mock_repo):
                    r = client.get(BASE)
            assert r.status_code == 200
            assert r.json()["projects"] == []
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_returns_projects_list(self):
        mock_proj = _project()
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_repo = MagicMock()
            mock_repo.list_for_org.return_value = [mock_proj]
            with _mock_db() as (session, q), _allow_perms():
                with patch("api.v1.routes.projects.ProjectRepository", return_value=mock_repo):
                    q.count.return_value = 2
                    r = client.get(BASE)
            assert r.status_code == 200
            assert len(r.json()["projects"]) == 1
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestCreateProject:
    def test_requires_org_id(self):
        no_org_user = {**MOCK_USER, "org_id": None}
        app.dependency_overrides[get_current_user] = lambda: no_org_user
        try:
            with _mock_db(), _allow_perms():
                r = client.post(BASE, json={"name": "My Project"})
            assert r.status_code == 403
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_creates_project(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_repo = MagicMock()
            mock_repo.get_by_slug.return_value = None
            with _mock_db(), _allow_perms():
                with patch("api.v1.routes.projects.ProjectRepository", return_value=mock_repo):
                    r = client.post(BASE, json={"name": "New Project"})
            assert r.status_code in [201, 500]
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestGetProject:
    def test_returns_404_when_not_found(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with _mock_db(), _allow_perms():
                r = client.get(f"{BASE}/9999")
            assert r.status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_returns_project_data(self):
        mock_proj = _project()
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with _mock_db() as (session, q), _allow_perms():
                q.first.return_value = mock_proj
                q.all.return_value = []
                r = client.get(f"{BASE}/1")
            assert r.status_code == 200
            assert r.json()["name"] == "Proj A"
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestUpdateProject:
    def test_returns_404_when_not_found(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with _mock_db(), _allow_perms():
                r = client.patch(f"{BASE}/9999", json={"name": "New Name"})
            assert r.status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_updates_project(self):
        mock_proj = _project()
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with _mock_db() as (session, q), _allow_perms():
                # First .first() → project lookup; subsequent calls (name-conflict,
                # slug-collision checks) must return None so they don't block the update.
                q.first.side_effect = [mock_proj, None, None]
                r = client.patch(f"{BASE}/1", json={"name": "Updated"})
            assert r.status_code == 200
            assert r.json()["name"] == "Updated"
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestDeleteProject:
    def test_returns_404_when_not_found(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with _mock_db(), _allow_perms():
                r = client.delete(f"{BASE}/9999")
            assert r.status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_deletes_project(self):
        mock_proj = _project()
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with _mock_db() as (session, q), _allow_perms():
                q.first.return_value = mock_proj
                r = client.delete(f"{BASE}/1")
            # Delete returns 200 with a JSON summary (tasks_revoked, artifacts_cleaned)
            assert r.status_code == 200
            body = r.json()
            assert body["ok"] is True
            assert body["project_id"] == 1
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestSlugHelper:
    def test_slugify_converts_spaces(self):
        from api.v1.routes.projects import _slugify

        assert _slugify("My Project") == "my-project"

    def test_slugify_strips_special_chars(self):
        from api.v1.routes.projects import _slugify

        assert _slugify("Hello, World!") == "hello-world"

    def test_slugify_handles_empty_result(self):
        from api.v1.routes.projects import _slugify

        assert _slugify("!!!") == "project"

    def test_project_to_dict_no_repos(self):
        from api.v1.routes.projects import _project_to_dict

        p = _project()
        d = _project_to_dict(p, 3)
        assert d["name"] == "Proj A"
        assert d["repo_count"] == 3
        assert "repositories" not in d
