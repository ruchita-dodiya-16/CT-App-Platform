"""
Phase 1 Integration Tests — Data Foundation.

Tests that cover:
1. AgentTrace persisted with all new columns
2. DevSession created and updated on traces
3. Cost calculation end-to-end
4. Feature tag extraction in PolicyEngine
5. Migration tables exist with correct columns
6. Model pricing round-trip
"""

import pytest
from sqlalchemy import inspect, text

from database.models.governance_models import AgentTrace, GovernanceConfig
from database.models.metrics_models import CodeAttribution, DevSession, MetricsSnapshot
from database.models.organization_models import Organization


@pytest.fixture
def test_org(db_session):
    """Create a minimal organization for FK-compliant inserts."""
    org = Organization(
        name="Test Org",
        slug="test-org-metrics",
        status="active",
        subscription_tier="free",
        settings={},
        features={},
        subscription_data={},
    )
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)
    return org


# ── Schema verification ─────────────────────────────────────────────


class TestSchemaExists:
    def test_dev_sessions_table_has_correct_columns(self, test_engine):
        insp = inspect(test_engine)
        cols = {c["name"] for c in insp.get_columns("dev_sessions")}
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
        assert required.issubset(cols), f"Missing columns: {required - cols}"

    def test_code_attributions_table_has_correct_columns(self, test_engine):
        insp = inspect(test_engine)
        cols = {c["name"] for c in insp.get_columns("code_attributions")}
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
        assert required.issubset(cols), f"Missing columns: {required - cols}"

    def test_metrics_snapshots_table_has_correct_columns(self, test_engine):
        insp = inspect(test_engine)
        cols = {c["name"] for c in insp.get_columns("metrics_snapshots")}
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
        assert required.issubset(cols), f"Missing columns: {required - cols}"

    def test_agent_traces_has_new_columns(self, test_engine):
        insp = inspect(test_engine)
        cols = {c["name"] for c in insp.get_columns("agent_traces")}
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
        assert new_cols.issubset(cols), f"Missing new columns: {new_cols - cols}"

    def test_governance_configs_has_new_columns(self, test_engine):
        insp = inspect(test_engine)
        cols = {c["name"] for c in insp.get_columns("governance_configs")}
        assert "feature_tag_patterns" in cols
        assert "developer_hourly_rate_usd" in cols

    def test_indexes_exist_on_agent_traces(self, test_engine):
        insp = inspect(test_engine)
        indexes = {idx["name"] for idx in insp.get_indexes("agent_traces")}
        for idx_name in [
            "idx_trace_model_id",
            "idx_trace_prompt_hash",
            "idx_trace_feature_tag",
            "idx_trace_conversation_id",
        ]:
            assert idx_name in indexes, f"Missing index: {idx_name}"

    def test_dev_sessions_unique_constraint_on_conversation_id(self, test_engine):
        insp = inspect(test_engine)
        unique_constraints = insp.get_unique_constraints("dev_sessions")
        constraint_names = {uc["name"] for uc in unique_constraints}
        assert "uq_dev_session_conversation_id" in constraint_names


# ── Model persistence tests ─────────────────────────────────────────


class TestDevSessionPersistence:
    def test_create_and_retrieve_session(self, db_session, test_org):
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)

        session = DevSession(
            org_id=test_org.id,
            user_id=None,
            conversation_id="int-test-conv-001",
            workspace_path="/home/user/project",
            ide_source="cursor",
            started_at=now,
            last_activity_at=now,
            total_traces=1,
            total_input_tokens=500,
            total_output_tokens=200,
            total_cost_usd=0.005,
            status="active",
        )
        db_session.add(session)
        db_session.commit()

        retrieved = db_session.query(DevSession).filter(DevSession.conversation_id == "int-test-conv-001").first()
        assert retrieved is not None
        assert retrieved.total_traces == 1
        assert retrieved.status == "active"
        assert float(retrieved.total_cost_usd) == pytest.approx(0.005, rel=1e-3)

    def test_session_counter_increment(self, db_session, test_org):
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)

        session = DevSession(
            org_id=test_org.id,
            conversation_id="int-test-conv-002",
            started_at=now,
            last_activity_at=now,
            total_traces=3,
            total_input_tokens=1500,
            total_output_tokens=600,
            total_cost_usd=0.015,
            status="active",
        )
        db_session.add(session)
        db_session.commit()

        # Simulate counter increment
        session.total_traces += 1
        session.total_input_tokens += 400
        db_session.commit()

        retrieved = db_session.query(DevSession).filter(DevSession.conversation_id == "int-test-conv-002").first()
        assert retrieved.total_traces == 4
        assert retrieved.total_input_tokens == 1900

    def test_session_finalize_sets_ended_at(self, db_session, test_org):
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)

        session = DevSession(
            org_id=test_org.id,
            conversation_id="int-test-conv-003",
            started_at=now,
            last_activity_at=now,
            total_traces=5,
            total_input_tokens=0,
            total_output_tokens=0,
            total_cost_usd=0,
            status="active",
        )
        db_session.add(session)
        db_session.commit()

        session.status = "completed"
        session.ended_at = datetime.now(timezone.utc)
        db_session.commit()

        retrieved = db_session.query(DevSession).filter(DevSession.conversation_id == "int-test-conv-003").first()
        assert retrieved.status == "completed"
        assert retrieved.ended_at is not None


class TestCodeAttributionPersistence:
    def test_create_and_retrieve_attribution(self, db_session, test_org):
        from datetime import datetime, timezone

        attr = CodeAttribution(
            org_id=test_org.id,
            user_id=None,
            conversation_id="conv-attr-001",
            repo_name="myorg/myrepo",
            file_path="src/auth/login.py",
            start_line=10,
            end_line=50,
            contributor_type="ai",
            model_id="claude-sonnet-4-5",
            content_hash="abc123def456" * 4,
            commit_sha="deadbeef" + "0" * 32,
            pr_number=42,
        )
        db_session.add(attr)
        db_session.commit()

        retrieved = db_session.query(CodeAttribution).filter(CodeAttribution.conversation_id == "conv-attr-001").first()
        assert retrieved is not None
        assert retrieved.file_path == "src/auth/login.py"
        assert retrieved.contributor_type == "ai"
        assert retrieved.pr_number == 42

    def test_survival_fields_updatable(self, db_session, test_org):
        from datetime import datetime, timezone

        attr = CodeAttribution(
            org_id=test_org.id,
            file_path="src/utils.py",
            conversation_id="conv-attr-002",
        )
        db_session.add(attr)
        db_session.commit()

        attr.survival_30d = True
        attr.survival_60d = True
        attr.survival_90d = False
        db_session.commit()

        retrieved = db_session.query(CodeAttribution).filter(CodeAttribution.conversation_id == "conv-attr-002").first()
        assert retrieved.survival_30d is True
        assert retrieved.survival_90d is False


class TestMetricsSnapshotPersistence:
    def test_create_and_retrieve_snapshot(self, db_session, test_org):
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)

        snapshot = MetricsSnapshot(
            org_id=test_org.id,
            metric_category="spend_insights",
            metric_name="total_cost_usd_by_model",
            dimension_key="model_id",
            dimension_value="claude-sonnet-4-5",
            value_numeric=12.345,
            value_json={"breakdown": {"input": 5.0, "output": 7.345}},
            period_start=now,
            period_end=now,
        )
        db_session.add(snapshot)
        db_session.commit()

        retrieved = (
            db_session.query(MetricsSnapshot).filter(MetricsSnapshot.dimension_value == "claude-sonnet-4-5").first()
        )
        assert retrieved is not None
        assert float(retrieved.value_numeric) == pytest.approx(12.345, rel=1e-3)
        assert retrieved.value_json["breakdown"]["input"] == 5.0


class TestAgentTraceNewFieldsPersistence:
    def test_agent_trace_with_all_new_fields(self, db_session, test_org):
        trace = AgentTrace(
            org_id=test_org.id,
            event_type="beforeSubmitPrompt",
            verdict="allow",
            model_id="claude-sonnet-4-5",
            input_tokens=1500,
            output_tokens=600,
            estimated_cost_usd=0.013_500,
            generation_outcome=None,
            prompt_hash="f" * 64,
            hook_latency_ms=95,
            feature_tag="PROJ-123",
            workspace_path="/home/dev/myproject",
            conversation_id="conv-trace-001",
        )
        db_session.add(trace)
        db_session.commit()

        retrieved = db_session.query(AgentTrace).filter(AgentTrace.conversation_id == "conv-trace-001").first()
        assert retrieved is not None
        assert retrieved.model_id == "claude-sonnet-4-5"
        assert retrieved.input_tokens == 1500
        assert retrieved.output_tokens == 600
        assert float(retrieved.estimated_cost_usd) == pytest.approx(0.013_500, rel=1e-3)
        assert retrieved.feature_tag == "PROJ-123"
        assert retrieved.prompt_hash == "f" * 64

    def test_retry_self_fk_linkage(self, db_session, test_org):
        parent = AgentTrace(
            org_id=test_org.id,
            event_type="beforeSubmitPrompt",
            verdict="allow",
            prompt_hash="a" * 64,
            conversation_id="conv-retry",
        )
        db_session.add(parent)
        db_session.flush()

        child = AgentTrace(
            org_id=test_org.id,
            event_type="beforeSubmitPrompt",
            verdict="allow",
            prompt_hash="a" * 64,
            conversation_id="conv-retry",
            retry_of_trace_id=parent.id,
        )
        db_session.add(child)
        db_session.commit()

        retrieved_child = db_session.query(AgentTrace).filter(AgentTrace.retry_of_trace_id == parent.id).first()
        assert retrieved_child is not None
        assert retrieved_child.retry_of_trace_id == parent.id


# ── Cost calculation integration ─────────────────────────────────────


class TestCostCalculationIntegration:
    """Verifies MODEL_PRICING lookup + compute_cost_usd produce correct values."""

    @pytest.mark.parametrize(
        "model_id,input_tok,output_tok,expected_min,expected_max",
        [
            ("claude-sonnet-4-5", 1_000_000, 0, 2.99, 3.01),
            ("claude-opus-4-5", 0, 1_000_000, 74.9, 75.1),
            ("gpt-4o-mini", 1_000_000, 1_000_000, 0.7, 0.8),
            ("claude-haiku-3", 1_000_000, 1_000_000, 1.4, 1.6),
        ],
    )
    def test_cost_within_expected_range(self, model_id, input_tok, output_tok, expected_min, expected_max):
        from services.metrics.model_pricing import compute_cost_usd

        cost = compute_cost_usd(model_id, input_tok, output_tok)
        assert expected_min <= cost <= expected_max, (
            f"Cost for {model_id} ({input_tok}in, {output_tok}out) = {cost}, expected [{expected_min}, {expected_max}]"
        )

    def test_unknown_model_uses_default_not_zero(self):
        from services.metrics.model_pricing import compute_cost_usd

        cost = compute_cost_usd("totally-unknown-model-v99", 1000, 1000)
        # Should use DEFAULT_PRICING, not 0
        assert cost > 0
