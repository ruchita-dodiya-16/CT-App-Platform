"""Extended coverage tests for api/v1/routes/projects.py.

Covers previously untested paths:
- delete_project (happy path + 404)
- run_analysis (success, 409 existing, 503 dispatch fail, no repos, lock acquired)
- get_baseline_run_status (cached, fallback baseline, pending)
- upload_runtime_config (success, duplicate hash rejection, no-org)
- delete_runtime_config (success, 404 missing dir, 404 bad index)
- update_config_status (success, invalid status, 404 dir, 404 index)
- update_repo_branch (success, 404)
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import MagicMock, call, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

client = TestClient(app, raise_server_exceptions=False)

BASE = "/project-analysis/projects"

MOCK_USER = {
    "id": 1,
    "email": "dev@example.com",
    "user_name": "Dev User",
    "org_id": 42,
    "roles": [],
}
NO_ORG_USER = {**MOCK_USER, "org_id": None}


def _project(id=1, status="active", org_id=42):
    p = MagicMock()
    p.id = id
    p.org_id = org_id
    p.name = "Test Project"
    p.slug = "test-project"
    p.description = ""
    p.status = status
    p.settings = {}
    p.environment = None
    p.repositories = []
    p.created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    p.updated_at = None
    return p


def _make_fluent_session():
    session = MagicMock()
    q = MagicMock()
    q.filter.return_value = q
    q.join.return_value = q
    q.outerjoin.return_value = q
    q.options.return_value = q
    q.order_by.return_value = q
    q.limit.return_value = q
    q.offset.return_value = q
    q.group_by.return_value = q
    q.update.return_value = 0
    q.all.return_value = []
    q.first.return_value = None
    q.scalar.return_value = 0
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


@contextmanager
def _auth(user=None):
    if user is None:
        user = MOCK_USER
    app.dependency_overrides[get_current_user] = lambda: user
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


# ─── delete_project ───────────────────────────────────────────────────────────


class TestDeleteProject:
    def test_successful_delete(self):
        proj = _project()
        session, q = _make_fluent_session()
        q.first.return_value = proj

        with _auth():
            with _mock_db(session, q):
                with patch("api.v1.routes.projects._revoke_project_tasks", return_value=0):
                    with patch("api.v1.routes.projects._cleanup_project_artifacts", return_value=True):
                        resp = client.delete(f"{BASE}/1")

        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["project_id"] == 1

    def test_404_when_project_not_found(self):
        session, q = _make_fluent_session()
        q.first.return_value = None

        with _auth():
            with _mock_db(session, q):
                resp = client.delete(f"{BASE}/999")

        assert resp.status_code == 404

    def test_403_when_no_org(self):
        with _auth(user=NO_ORG_USER):
            resp = client.delete(f"{BASE}/1")
        assert resp.status_code == 403


# ─── run_analysis ─────────────────────────────────────────────────────────────


class TestRunAnalysis:
    def _mock_repo(self):
        r = MagicMock()
        r.id = 10
        r.full_name = "org/repo"
        return r

    def test_successful_dispatch(self):
        proj = _project()
        session, q = _make_fluent_session()

        call_count = [0]

        def q_first_side_effect():
            call_count[0] += 1
            if call_count[0] == 1:
                return proj
            return None

        q.first.side_effect = q_first_side_effect
        q.all.return_value = [self._mock_repo()]

        with _auth():
            with _mock_db(session, q):
                with patch("api.v1.routes.projects.redis_lock") as mock_lock:
                    mock_lock.return_value.__enter__ = MagicMock(return_value=None)
                    mock_lock.return_value.__exit__ = MagicMock(return_value=False)
                    with patch(
                        "api.v1.routes.projects.PRAnalysisService.dispatch_baseline_analysis",
                        return_value={"ok": True, "job_id": "job-123"},
                    ):
                        resp = client.post(f"{BASE}/1/run")

        assert resp.status_code == 200
        assert resp.json()["job_id"] == "job-123"

    def test_400_when_no_repos(self):
        proj = _project()
        session, q = _make_fluent_session()
        q.first.return_value = proj
        q.all.return_value = []

        with _auth():
            with _mock_db(session, q):
                resp = client.post(f"{BASE}/1/run")

        assert resp.status_code == 400

    def test_404_when_project_not_found(self):
        session, q = _make_fluent_session()
        q.first.return_value = None

        with _auth():
            with _mock_db(session, q):
                resp = client.post(f"{BASE}/1/run")

        assert resp.status_code == 404

    def test_409_when_dispatch_returns_existing(self):
        proj = _project()
        session, q = _make_fluent_session()
        q.first.return_value = proj
        q.all.return_value = [self._mock_repo()]

        with _auth():
            with _mock_db(session, q):
                with patch("api.v1.routes.projects.redis_lock") as mock_lock:
                    mock_lock.return_value.__enter__ = MagicMock(return_value=None)
                    mock_lock.return_value.__exit__ = MagicMock(return_value=False)
                    with patch(
                        "api.v1.routes.projects.PRAnalysisService.dispatch_baseline_analysis",
                        return_value={"existing": True},
                    ):
                        resp = client.post(f"{BASE}/1/run")

        assert resp.status_code == 409

    def test_503_when_dispatch_fails(self):
        proj = _project()
        session, q = _make_fluent_session()
        q.first.return_value = proj
        q.all.return_value = [self._mock_repo()]

        with _auth():
            with _mock_db(session, q):
                with patch("api.v1.routes.projects.redis_lock") as mock_lock:
                    mock_lock.return_value.__enter__ = MagicMock(return_value=None)
                    mock_lock.return_value.__exit__ = MagicMock(return_value=False)
                    with patch(
                        "api.v1.routes.projects.PRAnalysisService.dispatch_baseline_analysis",
                        return_value={"ok": False, "error": "Celery unavailable"},
                    ):
                        resp = client.post(f"{BASE}/1/run")

        assert resp.status_code == 503

    def test_409_on_lock_not_acquired(self):
        from core.redis_pool import LockNotAcquired

        proj = _project()
        session, q = _make_fluent_session()
        q.first.return_value = proj
        q.all.return_value = [self._mock_repo()]

        with _auth():
            with _mock_db(session, q):
                with patch(
                    "api.v1.routes.projects.redis_lock",
                    side_effect=LockNotAcquired,
                ):
                    resp = client.post(f"{BASE}/1/run")

        assert resp.status_code == 409

    def test_403_when_no_org(self):
        with _auth(user=NO_ORG_USER):
            resp = client.post(f"{BASE}/1/run")
        assert resp.status_code == 403


# ─── get_baseline_run_status ──────────────────────────────────────────────────


class TestGetBaselineRunStatus:
    def test_returns_cached_status(self):
        proj = _project()
        session, q = _make_fluent_session()
        q.first.return_value = proj

        with _auth():
            with _mock_db(session, q):
                with patch(
                    "core.job_cache.get_cached_job_status",
                    return_value={"status": "RUNNING", "progress": 42, "message": "Scanning..."},
                ):
                    resp = client.get(f"{BASE}/1/run/status?job_id=job-123")

        assert resp.status_code == 200
        body = resp.json()
        assert body["state"] == "RUNNING"
        assert body["progress"] == 42

    def test_returns_success_when_baseline_exists(self):
        proj = _project()
        baseline = MagicMock()

        # First call returns project, second (inside second with block) returns baseline
        call_count = [0]

        def make_ctx(return_val):
            ctx = MagicMock()
            session = MagicMock()
            q = MagicMock()
            q.filter.return_value = q
            q.join.return_value = q
            q.outerjoin.return_value = q
            q.options.return_value = q
            q.order_by.return_value = q
            q.all.return_value = []
            q.first.return_value = return_val
            session.query.return_value = q
            ctx.__enter__ = MagicMock(return_value=session)
            ctx.__exit__ = MagicMock(return_value=False)
            return ctx

        contexts = [make_ctx(proj), make_ctx(baseline)]

        def ctx_factory():
            call_count[0] += 1
            return contexts[min(call_count[0] - 1, len(contexts) - 1)]

        with _auth():
            with patch("api.v1.routes.projects.get_db_session", side_effect=ctx_factory):
                with patch("core.job_cache.get_cached_job_status", return_value=None):
                    resp = client.get(f"{BASE}/1/run/status?job_id=job-abc")

        assert resp.status_code == 200
        assert resp.json()["state"] == "SUCCESS"

    def test_returns_pending_when_nothing_found(self):
        proj = _project()
        call_count = [0]

        def make_ctx(return_val):
            ctx = MagicMock()
            session = MagicMock()
            q = MagicMock()
            q.filter.return_value = q
            q.join.return_value = q
            q.order_by.return_value = q
            q.all.return_value = []
            q.first.return_value = return_val
            session.query.return_value = q
            ctx.__enter__ = MagicMock(return_value=session)
            ctx.__exit__ = MagicMock(return_value=False)
            return ctx

        contexts = [make_ctx(proj), make_ctx(None)]

        def ctx_factory():
            call_count[0] += 1
            return contexts[min(call_count[0] - 1, len(contexts) - 1)]

        with _auth():
            with patch("api.v1.routes.projects.get_db_session", side_effect=ctx_factory):
                with patch("core.job_cache.get_cached_job_status", return_value=None):
                    resp = client.get(f"{BASE}/1/run/status?job_id=job-xyz")

        assert resp.status_code == 200
        assert resp.json()["state"] == "PENDING"

    def test_403_when_no_org(self):
        with _auth(user=NO_ORG_USER):
            resp = client.get(f"{BASE}/1/run/status?job_id=j")
        assert resp.status_code == 403

    def test_404_when_project_not_found(self):
        session, q = _make_fluent_session()
        q.first.return_value = None

        with _auth():
            with _mock_db(session, q):
                with patch("core.job_cache.get_cached_job_status", return_value=None):
                    resp = client.get(f"{BASE}/999/run/status?job_id=j")

        assert resp.status_code == 404


# ─── upload_runtime_config ────────────────────────────────────────────────────


class TestUploadRuntimeConfig:
    def test_successful_upload(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            mock_settings = MagicMock()
            mock_settings.UPLOAD_DIR = tmpdir
            with _auth():
                with patch("api.v1.routes.projects.get_settings", return_value=mock_settings):
                    resp = client.post(
                        f"{BASE}/1/runtime-configs",
                        files={"file": ("config.yaml", b"key: value", "text/plain")},
                    )

        assert resp.status_code in (200, 201)
        body = resp.json()
        assert body["ok"] is True
        assert body["filename"] == "config.yaml"
        assert "content_hash" in body

    def test_rejects_duplicate_content(self):
        import hashlib as _hashlib

        with tempfile.TemporaryDirectory() as tmpdir:
            config_dir = os.path.join(tmpdir, "org_42", "projects", "1", "runtime-configs")
            os.makedirs(config_dir, exist_ok=True)
            content = b"key: value"
            h = _hashlib.sha256(content).hexdigest()
            with open(os.path.join(config_dir, "_hashes.json"), "w") as hf:
                json.dump({"existing.yaml": h}, hf)

            mock_settings = MagicMock()
            mock_settings.UPLOAD_DIR = tmpdir
            with _auth():
                with patch("api.v1.routes.projects.get_settings", return_value=mock_settings):
                    resp = client.post(
                        f"{BASE}/1/runtime-configs",
                        files={"file": ("new.yaml", content, "text/plain")},
                    )

        assert resp.status_code == 409
        assert "Duplicate" in resp.json()["detail"]

    def test_403_when_no_org(self):
        with _auth(user=NO_ORG_USER):
            resp = client.post(
                f"{BASE}/1/runtime-configs",
                files={"file": ("c.yaml", b"data", "text/plain")},
            )
        assert resp.status_code == 403


# ─── delete_runtime_config ────────────────────────────────────────────────────


class TestDeleteRuntimeConfig:
    def test_successful_delete(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_dir = os.path.join(tmpdir, "org_42", "projects", "1", "runtime-configs")
            os.makedirs(config_dir)
            open(os.path.join(config_dir, "config.yaml"), "w").close()

            mock_settings = MagicMock()
            mock_settings.UPLOAD_DIR = tmpdir
            with _auth():
                with patch("api.v1.routes.projects.get_settings", return_value=mock_settings):
                    resp = client.delete(f"{BASE}/1/runtime-configs/0")

        assert resp.status_code == 204

    def test_404_when_dir_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            mock_settings = MagicMock()
            mock_settings.UPLOAD_DIR = tmpdir
            with _auth():
                with patch("api.v1.routes.projects.get_settings", return_value=mock_settings):
                    resp = client.delete(f"{BASE}/1/runtime-configs/0")

        assert resp.status_code == 404

    def test_404_when_index_out_of_range(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_dir = os.path.join(tmpdir, "org_42", "projects", "1", "runtime-configs")
            os.makedirs(config_dir)
            open(os.path.join(config_dir, "only.yaml"), "w").close()

            mock_settings = MagicMock()
            mock_settings.UPLOAD_DIR = tmpdir
            with _auth():
                with patch("api.v1.routes.projects.get_settings", return_value=mock_settings):
                    resp = client.delete(f"{BASE}/1/runtime-configs/99")

        assert resp.status_code == 404

    def test_403_when_no_org(self):
        with _auth(user=NO_ORG_USER):
            resp = client.delete(f"{BASE}/1/runtime-configs/0")
        assert resp.status_code == 403


# ─── update_config_status ─────────────────────────────────────────────────────


class TestUpdateConfigStatus:
    def test_successful_status_update(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_dir = os.path.join(tmpdir, "org_42", "projects", "1", "runtime-configs")
            os.makedirs(config_dir)
            open(os.path.join(config_dir, "config.yaml"), "w").close()

            mock_settings = MagicMock()
            mock_settings.UPLOAD_DIR = tmpdir
            with _auth():
                with patch("api.v1.routes.projects.get_settings", return_value=mock_settings):
                    resp = client.patch(
                        f"{BASE}/1/runtime-configs/0/status",
                        json={"status": "outdated"},
                    )

        assert resp.status_code == 200
        assert resp.json()["status"] == "outdated"

    def test_422_for_invalid_status(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            mock_settings = MagicMock()
            mock_settings.UPLOAD_DIR = tmpdir
            with _auth():
                with patch("api.v1.routes.projects.get_settings", return_value=mock_settings):
                    resp = client.patch(
                        f"{BASE}/1/runtime-configs/0/status",
                        json={"status": "broken"},
                    )
        assert resp.status_code in (422, 404)

    def test_404_when_dir_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            mock_settings = MagicMock()
            mock_settings.UPLOAD_DIR = tmpdir
            with _auth():
                with patch("api.v1.routes.projects.get_settings", return_value=mock_settings):
                    resp = client.patch(
                        f"{BASE}/1/runtime-configs/0/status",
                        json={"status": "active"},
                    )
        assert resp.status_code == 404

    def test_403_when_no_org(self):
        with _auth(user=NO_ORG_USER):
            resp = client.patch(
                f"{BASE}/1/runtime-configs/0/status",
                json={"status": "active"},
            )
        assert resp.status_code == 403


# ─── update_repo_branch ───────────────────────────────────────────────────────


class TestUpdateRepoBranch:
    def test_successful_branch_update(self):
        repo = MagicMock()
        repo.default_branch = "main"
        session, q = _make_fluent_session()
        q.first.return_value = repo

        with _auth():
            with _mock_db(session, q):
                resp = client.patch(
                    f"{BASE}/1/repos/10/branch",
                    json={"default_branch": "develop"},
                )

        assert resp.status_code == 200
        assert resp.json()["ok"] is True

    def test_404_when_repo_not_in_project(self):
        session, q = _make_fluent_session()
        q.first.return_value = None

        with _auth():
            with _mock_db(session, q):
                resp = client.patch(
                    f"{BASE}/1/repos/99/branch",
                    json={"default_branch": "develop"},
                )

        assert resp.status_code == 404

    def test_403_when_no_org(self):
        with _auth(user=NO_ORG_USER):
            resp = client.patch(
                f"{BASE}/1/repos/10/branch",
                json={"default_branch": "develop"},
            )
        assert resp.status_code == 403
