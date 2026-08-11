"""Coverage tests for metrics service modules.

Targets:
  - services/metrics/code_survival.py
  - services/metrics/pr_lifecycle_metrics.py
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

# ===========================================================================
# services/metrics/code_survival.py
# ===========================================================================


class TestCheckLineSurvivedViaPlugin:
    """Unit tests for _check_line_survived_via_plugin."""

    def _call(self, org_id=1, file_path="app/main.py", content_hash=None, branch_name=None):
        from services.metrics.code_survival import _check_line_survived_via_plugin

        return _check_line_survived_via_plugin(
            org_id=org_id,
            file_path=file_path,
            content_hash=content_hash,
            branch_name=branch_name,
        )

    def test_exception_fallback_returns_true(self):
        """PluginRegistry.list_active_for_org doesn't exist → exception caught → True."""
        result = self._call()
        assert result is True

    def test_plugin_blame_returns_none_returns_true(self):
        plugin = MagicMock()
        plugin.plugin_type = "github"
        plugin.get_file_blame.return_value = None
        PluginRegistry = MagicMock()
        PluginRegistry.list_active_for_org.return_value = [plugin]
        with patch.dict("sys.modules", {"plugins.registry": MagicMock(PluginRegistry=PluginRegistry)}):
            from importlib import import_module

            # Use create=True so patch can inject into the already-loaded module
            with patch("plugins.registry.PluginRegistry", PluginRegistry):
                result = self._call()
        assert result is True

    def test_plugin_blame_with_hash_found(self):
        plugin = MagicMock()
        plugin.plugin_type = "github"
        plugin.get_file_blame.return_value = {"hashes": ["abc123"]}
        PluginRegistry = MagicMock()
        PluginRegistry.list_active_for_org.return_value = [plugin]
        with patch("plugins.registry.PluginRegistry", PluginRegistry):
            result = self._call(content_hash="abc123")
        assert result is True

    def test_plugin_blame_with_hash_not_found(self):
        plugin = MagicMock()
        plugin.plugin_type = "github"
        plugin.get_file_blame.return_value = {"hashes": ["xyz"]}
        PluginRegistry = MagicMock()
        PluginRegistry.list_active_for_org.return_value = [plugin]
        with patch("plugins.registry.PluginRegistry", PluginRegistry):
            result = self._call(content_hash="abc123")
        assert result is False

    def test_no_matching_vcs_plugin_returns_true(self):
        plugin = MagicMock()
        plugin.plugin_type = "slack"  # not a vcs plugin
        PluginRegistry = MagicMock()
        PluginRegistry.list_active_for_org.return_value = [plugin]
        with patch("plugins.registry.PluginRegistry", PluginRegistry):
            result = self._call()
        assert result is True

    def test_plugin_blame_without_hash_truthy_result(self):
        plugin = MagicMock()
        plugin.plugin_type = "azure_devops"
        plugin.get_file_blame.return_value = {"lines": ["some content"]}
        PluginRegistry = MagicMock()
        PluginRegistry.list_active_for_org.return_value = [plugin]
        with patch("plugins.registry.PluginRegistry", PluginRegistry):
            result = self._call()
        assert result is True


class TestCheckSurvivalBatch:
    """Unit tests for check_survival_batch."""

    def _make_attr(self, file_path="app/main.py", content_hash=None, branch_name=None):
        attr = MagicMock()
        attr.file_path = file_path
        attr.content_hash = content_hash
        attr.branch_name = branch_name
        return attr

    def test_no_rows_returns_zero(self):
        from services.metrics.code_survival import check_survival_batch

        db = MagicMock()
        db.query.return_value.filter.return_value.limit.return_value.all.return_value = []

        result = check_survival_batch(db, org_id=1, age_days=30)
        assert result == 0
        db.commit.assert_not_called()

    def test_rows_updated_and_committed(self):
        from services.metrics.code_survival import check_survival_batch

        attr = self._make_attr()
        db = MagicMock()
        db.query.return_value.filter.return_value.limit.return_value.all.return_value = [attr]

        with patch(
            "services.metrics.code_survival._check_line_survived_via_plugin",
            return_value=True,
        ):
            result = check_survival_batch(db, org_id=1, age_days=30)

        assert result == 1
        db.commit.assert_called_once()
        # survival_30d set to True
        assert attr.survival_30d is True

    def test_commit_failure_returns_zero(self):
        from services.metrics.code_survival import check_survival_batch

        attr = self._make_attr()
        db = MagicMock()
        db.query.return_value.filter.return_value.limit.return_value.all.return_value = [attr]
        db.commit.side_effect = RuntimeError("db crash")

        with patch(
            "services.metrics.code_survival._check_line_survived_via_plugin",
            return_value=False,
        ):
            result = check_survival_batch(db, org_id=1, age_days=60)

        assert result == 0
        db.rollback.assert_called_once()

    def test_custom_age_days_uses_correct_column(self):
        from services.metrics.code_survival import check_survival_batch

        attr = self._make_attr()
        db = MagicMock()
        db.query.return_value.filter.return_value.limit.return_value.all.return_value = [attr]

        with patch(
            "services.metrics.code_survival._check_line_survived_via_plugin",
            return_value=True,
        ):
            check_survival_batch(db, org_id=1, age_days=90)

        assert attr.survival_90d is True


# ===========================================================================
# services/metrics/pr_lifecycle_metrics.py
# ===========================================================================

_NOW = datetime(2026, 1, 15, 12, 0, 0)


def _trace(
    intent=None,
    cost=0.01,
    outcome=None,
    ctx_pct=None,
    event_type=None,
    conv_id="conv-1",
    retry_of=None,
    created_at=None,
    branch="feature/x",
    org_id=1,
):
    t = MagicMock()
    t.prompt_intent = intent
    t.estimated_cost_usd = cost
    t.generation_outcome = outcome
    t.context_usage_pct = ctx_pct
    t.event_type = event_type
    t.conversation_id = conv_id
    t.retry_of_trace_id = retry_of
    t.created_at = created_at or _NOW
    t.branch_name = branch
    t.org_id = org_id
    return t


class TestComputePrePR:
    def test_no_traces_returns_empty(self):
        from services.metrics.pr_lifecycle_metrics import PrePRSummary, compute_pre_pr

        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = []

        result = compute_pre_pr(
            db,
            org_id=1,
            branch="feat/x",
            pr_opened_at=_NOW,
            period_start=_NOW,
            period_end=_NOW,
        )
        assert isinstance(result, PrePRSummary)
        assert result.trace_count == 0

    def test_with_traces_returns_populated_summary(self):
        from datetime import timedelta

        from services.metrics.pr_lifecycle_metrics import compute_pre_pr

        pr_opened = _NOW
        earlier = _NOW - timedelta(hours=2)
        traces = [
            _trace(
                intent="code_gen",
                cost=0.05,
                outcome="accepted",
                ctx_pct=60.0,
                event_type="tool_call",
                created_at=earlier,
            ),
            _trace(intent="debug", cost=0.02, outcome="rejected", ctx_pct=None, retry_of=1, created_at=earlier),
        ]
        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = traces

        result = compute_pre_pr(
            db,
            org_id=1,
            branch="feat/x",
            pr_opened_at=pr_opened,
            period_start=earlier - timedelta(hours=1),
            period_end=pr_opened,
        )
        assert result.trace_count == 2
        assert result.total_spend_usd > 0
        assert result.acceptance_rate >= 0
        assert "code_gen" in result.intent_distribution
        assert result.time_to_pr_hours is not None

    def test_compaction_events_counted(self):
        from datetime import timedelta

        from services.metrics.pr_lifecycle_metrics import compute_pre_pr

        earlier = _NOW - timedelta(hours=1)
        traces = [
            _trace(event_type="preCompact", created_at=earlier),
            _trace(event_type="PreCompact", created_at=earlier),
            _trace(event_type="tool_call", created_at=earlier),
        ]
        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = traces

        result = compute_pre_pr(db, org_id=1, branch="b", pr_opened_at=_NOW, period_start=earlier, period_end=_NOW)
        assert result.compaction_count == 2


class TestComputePostPR:
    def test_no_traces_returns_empty(self):
        from services.metrics.pr_lifecycle_metrics import PostPRSummary, compute_post_pr

        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = []
        db.query.return_value.filter.return_value.scalar.return_value = 1

        result = compute_post_pr(
            db,
            org_id=1,
            branch="feat/x",
            pr_opened_at=_NOW,
            pr_merged_at=None,
            period_start=_NOW,
            period_end=_NOW,
        )
        assert isinstance(result, PostPRSummary)
        assert result.trace_count == 0

    def test_with_traces_and_merged_at(self):
        from datetime import timedelta

        from services.metrics.pr_lifecycle_metrics import compute_post_pr

        pr_opened = _NOW
        pr_merged = _NOW + timedelta(hours=5)
        post_merge_time = pr_merged + timedelta(hours=1)
        traces = [
            _trace(intent="fix", cost=0.03, created_at=post_merge_time),
            _trace(intent="code_gen", cost=0.01, created_at=pr_opened + timedelta(minutes=30)),
        ]
        db = MagicMock()
        # main traces query
        db.query.return_value.filter.return_value.all.return_value = traces
        # pre_count subquery
        db.query.return_value.filter.return_value.scalar.return_value = 3

        result = compute_post_pr(
            db,
            org_id=1,
            branch="feat/x",
            pr_opened_at=pr_opened,
            pr_merged_at=pr_merged,
            period_start=pr_opened,
            period_end=pr_merged + timedelta(hours=2),
        )
        assert result.trace_count == 2
        assert result.post_merge_traces == 1
        assert result.ci_fix_traces == 1
        assert result.time_to_merge_hours == 5.0

    def test_with_pr_id_and_lineage(self):
        from datetime import timedelta

        from services.metrics.pr_lifecycle_metrics import compute_post_pr

        pr_opened = _NOW
        traces = [_trace(intent="debug", cost=0.02, created_at=pr_opened + timedelta(minutes=10))]

        fix_link = MagicMock()
        fix_link.lineage_type = "fix"
        fix_link.child_pr_id = 99
        fix_link.detection_method = "title_keyword"
        fix_link.confidence = 0.9

        enh_link = MagicMock()
        enh_link.lineage_type = "enhancement"
        enh_link.child_pr_id = 100
        enh_link.detection_method = "branch_pattern"
        enh_link.confidence = 0.7

        db = MagicMock()
        # main traces: first .all() call
        # lineage rows: second .all() call
        db.query.return_value.filter.return_value.all.side_effect = [traces, [fix_link, enh_link]]
        db.query.return_value.filter.return_value.scalar.return_value = 2

        result = compute_post_pr(
            db,
            org_id=1,
            branch="feat/x",
            pr_opened_at=pr_opened,
            pr_merged_at=None,
            period_start=pr_opened,
            period_end=pr_opened + timedelta(hours=2),
            pr_id=50,
        )
        assert result.fix_pr_count == 1
        assert result.enhancement_pr_count == 1
        assert len(result.fix_prs) == 2


class TestComputePRLifecycle:
    def _base_db(self):
        return MagicMock()

    def test_no_pr_found_by_number_returns_none(self):
        from services.metrics.pr_lifecycle_metrics import compute_pr_lifecycle

        db = self._base_db()
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter.return_value.order_by.return_value.first.return_value = None

        result = compute_pr_lifecycle(
            db,
            org_id=1,
            pr_number_or_branch=42,
            period_start=_NOW,
            period_end=_NOW,
        )
        assert result is None

    def test_no_pr_found_by_branch_returns_none(self):
        from services.metrics.pr_lifecycle_metrics import compute_pr_lifecycle

        db = self._base_db()
        db.query.return_value.filter.return_value.order_by.return_value.first.return_value = None

        result = compute_pr_lifecycle(
            db,
            org_id=1,
            pr_number_or_branch="feat/missing",
            period_start=_NOW,
            period_end=_NOW,
        )
        assert result is None

    def test_pr_with_no_branch_returns_none(self):
        from services.metrics.pr_lifecycle_metrics import compute_pr_lifecycle

        pr_run = MagicMock()
        pr_run.source_branch = None

        db = self._base_db()
        db.query.return_value.filter.return_value.first.return_value = pr_run

        result = compute_pr_lifecycle(
            db,
            org_id=1,
            pr_number_or_branch=1,
            period_start=_NOW,
            period_end=_NOW,
        )
        assert result is None

    def test_pr_found_returns_comparison(self):
        from datetime import timedelta

        from services.metrics.pr_lifecycle_metrics import PRLifecycleComparison, compute_pr_lifecycle

        pr_run = MagicMock()
        pr_run.source_branch = "feat/auth"
        pr_run.created_at = _NOW
        pr_run.id = 7
        pr_run.pr_number = 42
        pr_run.status = "open"

        db = self._base_db()
        db.query.return_value.filter.return_value.first.return_value = pr_run
        # pre_pr traces + post_pr traces both return empty lists
        db.query.return_value.filter.return_value.all.return_value = []
        db.query.return_value.filter.return_value.scalar.return_value = 1

        result = compute_pr_lifecycle(
            db,
            org_id=1,
            pr_number_or_branch=42,
            period_start=_NOW - timedelta(days=7),
            period_end=_NOW + timedelta(days=1),
        )
        assert isinstance(result, PRLifecycleComparison)
        assert result.branch == "feat/auth"


class TestPROrgFilter:
    def test_returns_filter_expression(self):
        from services.metrics.pr_lifecycle_metrics import _pr_org_filter

        PRAnalysisRun = MagicMock()
        PRAnalysisRun.project_id = MagicMock()
        db = MagicMock()
        db.query.return_value.filter.return_value.scalar_subquery.return_value = MagicMock()

        result = _pr_org_filter(PRAnalysisRun, db, org_id=1)
        # result is either a SQLAlchemy clause or False — just ensure no exception
        assert result is not None

    def test_exception_returns_false(self):
        from services.metrics.pr_lifecycle_metrics import _pr_org_filter

        PRAnalysisRun = MagicMock()
        db = MagicMock()
        db.query.side_effect = RuntimeError("db error")

        result = _pr_org_filter(PRAnalysisRun, db, org_id=1)
        assert result is False
