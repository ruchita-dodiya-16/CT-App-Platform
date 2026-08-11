"""Unit tests for tasks.pr_analysis_tasks.link_traces_to_pr Celery task.

Tests:
  - Happy path: edges created, pr_phase back-filled
  - Idempotency: already-linked traces are not re-processed
  - No source_branch: skip gracefully with informational result
  - pr_run not found: returns error result without raising
  - Batch processing: pagination fetches all traces across multiple pages
  - org_id resolved via Project model (not OrgRepository)
  - pr_phase only set when it was previously None (not overwritten)
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock, call, patch

import pytest

# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_pr_run(
    id=1,
    project_id=10,
    source_branch="feature/auth",
    pr_number=42,
    repo_full_name="org/repo",
    created_at=None,
):
    pr_run = MagicMock()
    pr_run.id = id
    pr_run.project_id = project_id
    pr_run.source_branch = source_branch
    pr_run.pr_number = pr_number
    pr_run.repo_full_name = repo_full_name
    pr_run.created_at = created_at or datetime(2026, 1, 15, tzinfo=timezone.utc)
    return pr_run


def _make_trace(id, branch_name="feature/auth", pr_phase=None, org_id=1):
    trace = MagicMock()
    trace.id = id
    trace.branch_name = branch_name
    trace.pr_phase = pr_phase
    trace.org_id = org_id
    return trace


def _make_project(org_id=1):
    project = MagicMock()
    project.org_id = org_id
    return project


# ── Tests ─────────────────────────────────────────────────────────────────────


class TestLinkTracesToPrHappyPath:
    def test_creates_edges_and_back_fills_pr_phase(self):
        pr_run = _make_pr_run()
        traces = [_make_trace(i) for i in range(3)]
        project = _make_project(org_id=1)

        db = MagicMock()
        db.get.side_effect = lambda model, id: pr_run if "PRAnalysisRun" in str(model) else project

        # Simulate paginated queries: first page has traces, second is empty
        query_mock = MagicMock()
        query_mock.filter.return_value.order_by.return_value.offset.return_value.limit.return_value.all.side_effect = [
            traces,  # first batch
            [],  # second batch — triggers loop exit
        ]
        # existing linked edges: empty
        db.execute.return_value.fetchall.return_value = []
        db.query.return_value = query_mock

        with (
            patch("tasks.pr_analysis_tasks.get_db_session") as mock_ctx,
            patch("services.metrics.relationship_builder.build_trace_relationship") as mock_rel,
        ):
            mock_ctx.return_value.__enter__ = lambda s: db
            mock_ctx.return_value.__exit__ = MagicMock(return_value=False)

            from tasks.pr_analysis_tasks import _link_traces_to_pr_impl

            # Use .run() to invoke the task body directly, bypassing Celery's
            # __call__ / ChainableTask wrapper (bind=True tasks need this in tests)
            result = _link_traces_to_pr_impl(MagicMock(), pr_run_id=1)

        assert result["ok"] is True
        assert result["linked"] == 3
        assert mock_rel.call_count == 3

        # pr_phase must be back-filled on all traces
        for trace in traces:
            assert trace.pr_phase == "pre_pr"

    def test_edge_metadata_includes_pr_run_id(self):
        pr_run = _make_pr_run()
        traces = [_make_trace(10)]
        project = _make_project()

        db = MagicMock()
        db.get.side_effect = lambda model, id: pr_run if "PRAnalysisRun" in str(model) else project
        query_mock = MagicMock()
        query_mock.filter.return_value.order_by.return_value.offset.return_value.limit.return_value.all.side_effect = [
            traces,
            [],
        ]
        db.execute.return_value.fetchall.return_value = []
        db.query.return_value = query_mock

        with (
            patch("tasks.pr_analysis_tasks.get_db_session") as mock_ctx,
            patch("services.metrics.relationship_builder.build_trace_relationship") as mock_rel,
        ):
            mock_ctx.return_value.__enter__ = lambda s: db
            mock_ctx.return_value.__exit__ = MagicMock(return_value=False)
            from tasks.pr_analysis_tasks import _link_traces_to_pr_impl

            _link_traces_to_pr_impl(MagicMock(), pr_run_id=1)

        kwargs = mock_rel.call_args.kwargs
        assert kwargs["metadata"]["pr_run_id"] == 1
        assert kwargs["metadata"]["source_branch"] == "feature/auth"
        assert kwargs["metadata"]["repo"] == "org/repo"


class TestLinkTracesToPrIdempotency:
    def test_already_linked_traces_skipped(self):
        pr_run = _make_pr_run()
        traces = [_make_trace(10), _make_trace(11)]
        project = _make_project()

        db = MagicMock()
        db.get.side_effect = lambda model, id: pr_run if "PRAnalysisRun" in str(model) else project
        query_mock = MagicMock()
        query_mock.filter.return_value.order_by.return_value.offset.return_value.limit.return_value.all.side_effect = [
            traces,
            [],
        ]
        db.query.return_value = query_mock

        # trace 10 already has an edge — only trace 11 should be linked
        db.execute.return_value.fetchall.return_value = [("10",)]

        with (
            patch("tasks.pr_analysis_tasks.get_db_session") as mock_ctx,
            patch("services.metrics.relationship_builder.build_trace_relationship") as mock_rel,
        ):
            mock_ctx.return_value.__enter__ = lambda s: db
            mock_ctx.return_value.__exit__ = MagicMock(return_value=False)
            from tasks.pr_analysis_tasks import _link_traces_to_pr_impl

            result = _link_traces_to_pr_impl(MagicMock(), pr_run_id=1)

        # linked counter is still 2 (both processed), but only 1 new edge
        assert result["linked"] == 2
        assert mock_rel.call_count == 1  # only trace 11 gets a new edge

    def test_pr_phase_not_overwritten_when_already_set(self):
        pr_run = _make_pr_run()
        trace = _make_trace(10, pr_phase="post_pr")  # already labelled
        project = _make_project()

        db = MagicMock()
        db.get.side_effect = lambda model, id: pr_run if "PRAnalysisRun" in str(model) else project
        query_mock = MagicMock()
        query_mock.filter.return_value.order_by.return_value.offset.return_value.limit.return_value.all.side_effect = [
            [trace],
            [],
        ]
        db.execute.return_value.fetchall.return_value = []
        db.query.return_value = query_mock

        with (
            patch("tasks.pr_analysis_tasks.get_db_session") as mock_ctx,
            patch("services.metrics.relationship_builder.build_trace_relationship"),
        ):
            mock_ctx.return_value.__enter__ = lambda s: db
            mock_ctx.return_value.__exit__ = MagicMock(return_value=False)
            from tasks.pr_analysis_tasks import _link_traces_to_pr_impl

            _link_traces_to_pr_impl(MagicMock(), pr_run_id=1)

        # Must not overwrite existing label
        assert trace.pr_phase == "post_pr"


class TestLinkTracesToPrGuardRails:
    def test_pr_run_not_found_returns_error(self):
        db = MagicMock()
        db.get.return_value = None  # PRAnalysisRun not found

        with patch("tasks.pr_analysis_tasks.get_db_session") as mock_ctx:
            mock_ctx.return_value.__enter__ = lambda s: db
            mock_ctx.return_value.__exit__ = MagicMock(return_value=False)
            from tasks.pr_analysis_tasks import _link_traces_to_pr_impl

            result = _link_traces_to_pr_impl(MagicMock(), pr_run_id=999)

        assert result["ok"] is False
        assert "not found" in result["error"]

    def test_no_source_branch_skips_gracefully(self):
        pr_run = _make_pr_run(source_branch=None)
        db = MagicMock()
        db.get.return_value = pr_run

        with patch("tasks.pr_analysis_tasks.get_db_session") as mock_ctx:
            mock_ctx.return_value.__enter__ = lambda s: db
            mock_ctx.return_value.__exit__ = MagicMock(return_value=False)
            from tasks.pr_analysis_tasks import _link_traces_to_pr_impl

            result = _link_traces_to_pr_impl(MagicMock(), pr_run_id=1)

        assert result["ok"] is True
        assert result["skipped"] == "no_source_branch"
        assert result["linked"] == 0

    def test_exception_triggers_retry(self):
        db = MagicMock()
        db.get.side_effect = RuntimeError("DB connection lost")

        self_mock = MagicMock()
        self_mock.retry.side_effect = RuntimeError("retrying")

        with patch("tasks.pr_analysis_tasks.get_db_session") as mock_ctx:
            mock_ctx.return_value.__enter__ = lambda s: db
            mock_ctx.return_value.__exit__ = MagicMock(return_value=False)
            from tasks.pr_analysis_tasks import _link_traces_to_pr_impl

            with pytest.raises(RuntimeError, match="retrying"):
                _link_traces_to_pr_impl(self_mock, pr_run_id=1)

        self_mock.retry.assert_called_once()


class TestLinkTracesToPrBatching:
    def test_multiple_batches_processed(self):
        """Verify the pagination loop fetches beyond the first batch."""
        pr_run = _make_pr_run()
        batch1 = [_make_trace(i) for i in range(200)]
        batch2 = [_make_trace(i + 200) for i in range(150)]
        project = _make_project()

        db = MagicMock()
        db.get.side_effect = lambda model, id: pr_run if "PRAnalysisRun" in str(model) else project
        query_mock = MagicMock()
        query_mock.filter.return_value.order_by.return_value.offset.return_value.limit.return_value.all.side_effect = [
            batch1,
            batch2,
            [],
        ]
        db.execute.return_value.fetchall.return_value = []
        db.query.return_value = query_mock

        with (
            patch("tasks.pr_analysis_tasks.get_db_session") as mock_ctx,
            patch("services.metrics.relationship_builder.build_trace_relationship"),
        ):
            mock_ctx.return_value.__enter__ = lambda s: db
            mock_ctx.return_value.__exit__ = MagicMock(return_value=False)
            from tasks.pr_analysis_tasks import _link_traces_to_pr_impl

            result = _link_traces_to_pr_impl(MagicMock(), pr_run_id=1)

        assert result["linked"] == 350

    def test_org_id_resolved_via_project_not_org_repository(self):
        """Critical: must use Project model, not OrgRepository, for org_id."""
        pr_run = _make_pr_run(project_id=99)
        project = _make_project(org_id=55)

        db = MagicMock()

        def _get(model, id):
            if "PRAnalysisRun" in str(model):
                return pr_run
            if "Project" in str(model) and id == 99:
                return project
            return None

        db.get.side_effect = _get
        query_mock = MagicMock()
        query_mock.filter.return_value.order_by.return_value.offset.return_value.limit.return_value.all.side_effect = [
            [_make_trace(1)],
            [],
        ]
        db.execute.return_value.fetchall.return_value = []
        db.query.return_value = query_mock

        captured_org_ids = []

        def _capture_rel(**kwargs):
            captured_org_ids.append(kwargs["org_id"])

        with (
            patch("tasks.pr_analysis_tasks.get_db_session") as mock_ctx,
            patch("services.metrics.relationship_builder.build_trace_relationship", side_effect=_capture_rel),
        ):
            mock_ctx.return_value.__enter__ = lambda s: db
            mock_ctx.return_value.__exit__ = MagicMock(return_value=False)
            from tasks.pr_analysis_tasks import _link_traces_to_pr_impl

            _link_traces_to_pr_impl(MagicMock(), pr_run_id=1)

        # org_id must come from Project.org_id (55), not any other source
        assert all(oid == 55 for oid in captured_org_ids), f"Expected org_id=55 from Project, got {captured_org_ids}"
