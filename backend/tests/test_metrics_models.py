"""Tests for database/models/metrics_models.py — model instantiation and schema."""

import pytest
from sqlalchemy import inspect

from database.models.metrics_models import CodeAttribution, DevSession, MetricsSnapshot


class TestDevSessionModel:
    def test_instantiation_with_required_fields(self):
        session = DevSession(
            org_id=1,
            conversation_id="conv-abc-123",
        )
        assert session.org_id == 1
        assert session.conversation_id == "conv-abc-123"

    def test_optional_fields_are_none_by_default(self):
        session = DevSession(org_id=1, conversation_id="conv-x")
        assert session.user_id is None
        assert session.workspace_path is None
        assert session.ide_source is None
        assert session.ended_at is None

    def test_table_name(self):
        assert DevSession.__tablename__ == "dev_sessions"

    def test_has_required_columns(self):
        mapper = inspect(DevSession)
        col_names = {c.key for c in mapper.columns}
        required = {
            "id",
            "org_id",
            "user_id",
            "conversation_id",
            "workspace_path",
            "ide_source",
            "started_at",
            "ended_at",
            "last_activity_at",
            "total_traces",
            "total_input_tokens",
            "total_output_tokens",
            "total_cost_usd",
            "status",
        }
        assert required.issubset(col_names), f"Missing columns: {required - col_names}"


class TestCodeAttributionModel:
    def test_instantiation_with_required_fields(self):
        attr = CodeAttribution(
            org_id=1,
            file_path="src/auth.py",
        )
        assert attr.org_id == 1
        assert attr.file_path == "src/auth.py"

    def test_contributor_type_defaults(self):
        attr = CodeAttribution(org_id=1, file_path="test.py")
        # server_default is "ai" but Python-side default is None until persisted
        assert attr.contributor_type is None or attr.contributor_type == "ai"

    def test_survival_fields_default_none(self):
        attr = CodeAttribution(org_id=1, file_path="test.py")
        assert attr.survival_30d is None
        assert attr.survival_60d is None
        assert attr.survival_90d is None

    def test_table_name(self):
        assert CodeAttribution.__tablename__ == "code_attributions"

    def test_has_agent_trace_spec_columns(self):
        mapper = inspect(CodeAttribution)
        col_names = {c.key for c in mapper.columns}
        required = {
            "id",
            "org_id",
            "user_id",
            "conversation_id",
            "repo_name",
            "file_path",
            "start_line",
            "end_line",
            "contributor_type",
            "model_id",
            "content_hash",
            "commit_sha",
            "pr_number",
            "survival_30d",
            "survival_60d",
            "survival_90d",
            "created_at",
        }
        assert required.issubset(col_names), f"Missing columns: {required - col_names}"


class TestMetricsSnapshotModel:
    def test_instantiation_with_required_fields(self):
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        snapshot = MetricsSnapshot(
            org_id=1,
            metric_category="spend_insights",
            metric_name="total_cost_usd",
            period_start=now,
            period_end=now,
        )
        assert snapshot.org_id == 1
        assert snapshot.metric_category == "spend_insights"
        assert snapshot.metric_name == "total_cost_usd"

    def test_dimension_fields_optional(self):
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        snapshot = MetricsSnapshot(
            org_id=1,
            metric_category="cat",
            metric_name="name",
            period_start=now,
            period_end=now,
        )
        assert snapshot.dimension_key is None
        assert snapshot.dimension_value is None

    def test_table_name(self):
        assert MetricsSnapshot.__tablename__ == "metrics_snapshots"

    def test_has_required_columns(self):
        mapper = inspect(MetricsSnapshot)
        col_names = {c.key for c in mapper.columns}
        required = {
            "id",
            "org_id",
            "metric_category",
            "metric_name",
            "dimension_key",
            "dimension_value",
            "value_numeric",
            "value_json",
            "period_start",
            "period_end",
            "computed_at",
        }
        assert required.issubset(col_names), f"Missing columns: {required - col_names}"


class TestAgentTraceNewColumns:
    def test_agent_trace_has_metrics_columns(self):
        from database.models.governance_models import AgentTrace

        mapper = inspect(AgentTrace)
        col_names = {c.key for c in mapper.columns}
        new_cols = {
            "model_id",
            "input_tokens",
            "output_tokens",
            "estimated_cost_usd",
            "generation_outcome",
            "prompt_hash",
            "retry_of_trace_id",
            "hook_latency_ms",
            "feature_tag",
            "workspace_path",
            "conversation_id",
        }
        assert new_cols.issubset(col_names), f"Missing new columns: {new_cols - col_names}"

    def test_agent_trace_instantiation_with_new_fields(self):
        from database.models.governance_models import AgentTrace

        trace = AgentTrace(
            org_id=1,
            event_type="beforeSubmitPrompt",
            verdict="allow",
            model_id="claude-sonnet-4-5",
            input_tokens=1000,
            output_tokens=500,
            estimated_cost_usd=0.001,
            generation_outcome="ACCEPTED",
            prompt_hash="abc123",
            hook_latency_ms=120,
            feature_tag="PROJ-123",
            workspace_path="/home/user/project",
            conversation_id="conv-xyz",
        )
        assert trace.model_id == "claude-sonnet-4-5"
        assert trace.input_tokens == 1000
        assert trace.output_tokens == 500
        assert trace.feature_tag == "PROJ-123"
        assert trace.conversation_id == "conv-xyz"


class TestGovernanceConfigNewColumns:
    def test_governance_config_has_feature_tag_patterns(self):
        from sqlalchemy import inspect

        from database.models.governance_models import GovernanceConfig

        mapper = inspect(GovernanceConfig)
        col_names = {c.key for c in mapper.columns}
        assert "feature_tag_patterns" in col_names
        assert "developer_hourly_rate_usd" in col_names
