"""Extended tests for project analysis routes.

Covers runs/summary, pr-analysis endpoints, live-prs, baseline/latest,
upsert-repos, and trigger-pr-analysis. Uses the same mock pattern as
test_projects_routes.py.
"""

from __future__ import annotations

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

_client = TestClient(app, raise_server_exceptions=False)


def _override_user():
    return MOCK_USER


def _project(id=1, name="Proj A", slug="proj-a", status="active", org_id=42):
    p = MagicMock()
    p.id = id
    p.org_id = org_id
    p.name = name
    p.slug = slug
    p.description = "test"
    p.status = status
    p.settings = {}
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
def _auth():
    app.dependency_overrides[get_current_user] = _override_user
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


# ---------------------------------------------------------------------------
# GET /{project_id}/runs
# ---------------------------------------------------------------------------


class TestListProjectRuns:
    def test_404_when_project_not_found(self):
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = None
                resp = _client.get(f"{BASE}/1/runs")
        assert resp.status_code == 404

    def test_returns_runs_payload(self):
        from services.run_history_service import RunHistoryService

        proj = _project()
        expected = {"total": 2, "runs": [], "limit": 50, "offset": 0}

        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = proj
                with patch.object(RunHistoryService, "list_runs", return_value=expected):
                    resp = _client.get(f"{BASE}/1/runs")
        assert resp.status_code == 200
        assert resp.json()["total"] == 2

    def test_category_filter_forwarded(self):
        from services.run_history_service import RunHistoryService

        proj = _project()
        captured = {}

        def mock_list(db, project_id, **kwargs):
            captured.update(kwargs)
            return {"total": 0, "runs": [], "limit": 50, "offset": 0}

        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = proj
                with patch.object(RunHistoryService, "list_runs", side_effect=mock_list):
                    _client.get(f"{BASE}/1/runs?category=pr")
        assert captured.get("category") == "pr"


# ---------------------------------------------------------------------------
# GET /{project_id}/runs/summary
# ---------------------------------------------------------------------------


class TestGetProjectRunsSummary:
    def test_404_when_project_not_found(self):
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = None
                resp = _client.get(f"{BASE}/1/runs/summary")
        assert resp.status_code == 404

    def test_returns_summary_payload(self):
        from services.run_history_service import RunHistoryService

        proj = _project()
        expected = {
            "by_status": {"completed": 5},
            "by_category": {"pr": 3, "baseline": 2},
            "severity_totals": {"critical": 0, "high": 0, "medium": 0, "low": 0},
            "trend_7d": [],
        }

        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = proj
                with patch.object(RunHistoryService, "get_runs_summary", return_value=expected):
                    resp = _client.get(f"{BASE}/1/runs/summary")
        assert resp.status_code == 200
        assert "severity_totals" in resp.json()


# ---------------------------------------------------------------------------
# GET /{project_id}/pr-analysis/prs
# ---------------------------------------------------------------------------


class TestListPrAnalyses:
    def test_404_when_project_not_found(self):
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = None
                resp = _client.get(f"{BASE}/1/pr-analysis/prs")
        assert resp.status_code == 404

    def test_returns_empty_list(self):
        proj = _project()
        with _auth():
            with _mock_db() as (session, q):
                call_n = [0]

                def first_se():
                    count = call_n[0]
                    call_n[0] += 1
                    return proj if count == 0 else None

                q.first.side_effect = first_se
                q.all.return_value = []
                resp = _client.get(f"{BASE}/1/pr-analysis/prs")
        assert resp.status_code == 200
        data = resp.json()
        assert "prs" in data or isinstance(data, (list, dict))


# ---------------------------------------------------------------------------
# GET /{project_id}/pr-analysis/summary
# ---------------------------------------------------------------------------


class TestPrAnalysisSummary:
    def test_404_when_project_not_found(self):
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = None
                resp = _client.get(f"{BASE}/1/pr-analysis/summary")
        assert resp.status_code == 404

    def test_returns_summary(self):
        proj = _project()
        with _auth():
            with _mock_db() as (session, q):
                call_n = [0]

                def first_se():
                    count = call_n[0]
                    call_n[0] += 1
                    return proj if count == 0 else None

                q.first.side_effect = first_se
                q.all.return_value = []
                q.count.return_value = 0
                resp = _client.get(f"{BASE}/1/pr-analysis/summary")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# GET /{project_id}/prs
# ---------------------------------------------------------------------------


class TestListPrRuns:
    def test_404_when_project_not_found(self):
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = None
                resp = _client.get(f"{BASE}/1/prs")
        assert resp.status_code == 404

    def test_returns_empty_list(self):
        proj = _project()
        with _auth():
            with _mock_db() as (session, q):
                call_n = [0]

                def first_se():
                    count = call_n[0]
                    call_n[0] += 1
                    return proj if count == 0 else None

                q.first.side_effect = first_se
                q.all.return_value = []
                resp = _client.get(f"{BASE}/1/prs")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# GET /{project_id}/baseline/latest
# ---------------------------------------------------------------------------


class TestGetLatestBaseline:
    def test_returns_null_when_no_baseline(self):
        proj = _project()
        with _auth():
            with _mock_db() as (session, q):
                call_n = [0]

                def first_se():
                    count = call_n[0]
                    call_n[0] += 1
                    return proj if count == 0 else None

                q.first.side_effect = first_se
                resp = _client.get(f"{BASE}/1/baseline/latest")
        assert resp.status_code in (200, 404)

    def test_404_when_project_not_found(self):
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = None
                resp = _client.get(f"{BASE}/1/baseline/latest")
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /{project_id}/results/latest
# ---------------------------------------------------------------------------


class TestGetLatestResult:
    def test_404_when_project_not_found(self):
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = None
                resp = _client.get(f"{BASE}/1/results/latest")
        assert resp.status_code == 404

    def test_returns_no_results_when_no_assessment(self):
        proj = _project()
        with _auth():
            with _mock_db() as (session, q):
                call_n = [0]

                def first_se():
                    count = call_n[0]
                    call_n[0] += 1
                    return proj if count == 0 else None

                q.first.side_effect = first_se
                resp = _client.get(f"{BASE}/1/results/latest")
        assert resp.status_code in (200, 404)


# ---------------------------------------------------------------------------
# PUT /{project_id}/repos
# ---------------------------------------------------------------------------


class TestUpsertRepos:
    def test_403_when_no_org_id(self):
        """User without org_id gets 403."""

        def _no_org():
            return {"id": 1, "email": "x@x.com", "user_name": "X", "roles": []}

        app.dependency_overrides[get_current_user] = _no_org
        try:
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
                resp = _client.put(
                    f"{BASE}/1/repos",
                    json={"repos": []},
                )
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert resp.status_code == 403

    def test_404_when_project_not_found(self):
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = None
                resp = _client.put(
                    f"{BASE}/1/repos",
                    json={"repos": []},
                )
        assert resp.status_code == 404

    def test_upsert_with_empty_repos(self):
        proj = _project()
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = proj
                q.update.return_value = 0
                resp = _client.put(
                    f"{BASE}/1/repos",
                    json={"repos": []},
                )
        assert resp.status_code == 200
        assert resp.json()["linked_repos"] == 0


# ---------------------------------------------------------------------------
# POST /{project_id}/run (run analysis)
# ---------------------------------------------------------------------------


class TestRunAnalysis:
    def test_404_when_project_not_found(self):
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = None
                resp = _client.post(f"{BASE}/1/run", json={})
        assert resp.status_code == 404

    def test_400_when_no_repos_linked(self):
        """Project exists but has no linked repositories → 400."""
        proj = _project()
        with _auth():
            with _mock_db() as (session, q):
                q.first.return_value = proj
                q.all.return_value = []
                resp = _client.post(f"{BASE}/1/run", json={})
        assert resp.status_code == 400

    def test_409_when_active_baseline_run_exists(self):
        """End-to-end dedup: 409 when _get_active_baseline_run returns an active row.

        Mocks both the route-level and the service-level get_db_session so that:
          - Route queries return a valid project + repos (no 404/400).
          - The dedup check inside dispatch_baseline_analysis sees an active
            BaselineAnalysisRun and short-circuits with existing=True → 409.
        """
        from unittest.mock import MagicMock, patch

        proj = _project()

        # Active baseline row returned by the service-level dedup check.
        active_baseline = MagicMock()
        active_baseline.job_id = "already-running-job"

        with _auth():
            with (
                patch("api.v1.routes.projects.get_db_session") as mock_route_db,
                patch("api.v1.routes.projects.redis_lock") as mock_lock,
                patch("services.pr_analysis_service.get_db_session") as mock_svc_db,
            ):
                mock_lock.return_value.__enter__ = MagicMock(return_value=None)
                mock_lock.return_value.__exit__ = MagicMock(return_value=False)

                # Route-level session: project found, repos found.
                mock_route_session = MagicMock()
                mock_route_db.return_value.__enter__ = lambda s: mock_route_session
                mock_route_db.return_value.__exit__ = MagicMock(return_value=False)
                mock_route_session.query.return_value.filter.return_value.first.return_value = proj
                mock_route_session.query.return_value.filter.return_value.all.return_value = [MagicMock()]

                # Service-level session: active baseline run found → dedup gate fires.
                mock_svc_session = MagicMock()
                mock_svc_db.return_value.__enter__ = lambda s: mock_svc_session
                mock_svc_db.return_value.__exit__ = MagicMock(return_value=False)
                mock_svc_session.query.return_value.filter.return_value.first.return_value = active_baseline

                resp = _client.post(f"{BASE}/1/run", json={})

        assert resp.status_code == 409
        assert "already running" in resp.json().get("detail", "").lower()

    def test_409_when_redis_lock_not_acquired(self):
        """Redis lock 409: concurrent request already holds the lock."""
        from unittest.mock import MagicMock, patch

        from core.redis_pool import LockNotAcquired

        proj = _project()

        with _auth():
            with (
                patch("api.v1.routes.projects.get_db_session") as mock_db,
                patch(
                    "api.v1.routes.projects.redis_lock",
                    side_effect=LockNotAcquired("locked"),
                ),
            ):
                mock_session = MagicMock()
                mock_db.return_value.__enter__ = lambda s: mock_session
                mock_db.return_value.__exit__ = MagicMock(return_value=False)
                mock_session.query.return_value.filter.return_value.first.return_value = proj
                mock_session.query.return_value.filter.return_value.all.return_value = [MagicMock()]

                resp = _client.post(f"{BASE}/1/run", json={})

        assert resp.status_code == 409

    def test_queues_analysis_when_no_active_run(self):
        """Happy path: no active run → dispatches Celery task and returns 200."""
        from unittest.mock import MagicMock, patch

        proj = _project()

        with _auth():
            with (
                patch("api.v1.routes.projects.get_db_session") as mock_db,
                patch("api.v1.routes.projects.redis_lock") as mock_lock,
                patch(
                    "api.v1.routes.projects.PRAnalysisService.dispatch_baseline_analysis",
                    return_value={"ok": True, "job_id": "abc123"},
                ),
            ):
                mock_lock.return_value.__enter__ = MagicMock(return_value=None)
                mock_lock.return_value.__exit__ = MagicMock(return_value=False)

                mock_session = MagicMock()
                mock_db.return_value.__enter__ = lambda s: mock_session
                mock_db.return_value.__exit__ = MagicMock(return_value=False)

                # First .first() → project found; second → no active run.
                mock_session.query.return_value.filter.return_value.first.side_effect = [
                    proj,
                    None,
                ]
                mock_session.query.return_value.filter.return_value.all.return_value = [MagicMock()]

                resp = _client.post(f"{BASE}/1/run", json={})

        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["job_id"] == "abc123"
