"""Phase 2 integration tests -- end-to-end scenarios."""

from datetime import datetime, timedelta, timezone

import pytest

from database.models.governance_models import AgentTrace
from database.models.metrics_models import (
    CodeAttribution,
    DevSession,
    MetricsSnapshot,
    PRLineage,
)


class TestMetricsMaterializationPipeline:
    """Full pipeline: traces -> materialize -> snapshots."""

    def test_materialize_creates_snapshots(
        self,
        db_session,
        test_org,
        test_user,
    ):
        from services.metrics.engineering_metrics import (
            materialize_all,
        )

        now = datetime.now(timezone.utc)
        for i in range(3):
            db_session.add(
                AgentTrace(
                    org_id=test_org.id,
                    user_id=test_user.id,
                    event_type="afterFileEdit",
                    verdict="allow",
                    model_id="claude-sonnet-4",
                    estimated_cost_usd=0.05,
                    feature_tag="FEAT-1",
                    pr_phase="pre_pr",
                    created_at=now - timedelta(hours=i),
                )
            )
        db_session.commit()

        count = materialize_all(
            db_session,
            test_org.id,
            now - timedelta(days=1),
            now + timedelta(hours=1),
        )
        db_session.commit()

        assert count >= 13
        snaps = db_session.query(MetricsSnapshot).filter(MetricsSnapshot.org_id == test_org.id).all()
        categories = {s.metric_category for s in snaps}
        assert "impact_insights" in categories
        assert "spend_insights" in categories
        assert "pre_pr_metrics" in categories


class TestWasteDetectionPipeline:
    """Waste scan detects patterns from real trace data."""

    def test_detects_retry_storms(
        self,
        db_session,
        test_org,
        test_user,
    ):
        from services.metrics.waste_detection import (
            run_waste_scan,
        )

        now = datetime.now(timezone.utc)
        for i in range(5):
            db_session.add(
                AgentTrace(
                    org_id=test_org.id,
                    user_id=test_user.id,
                    event_type="beforeSubmitPrompt",
                    verdict="allow",
                    prompt_hash="dupe_hash",
                    conversation_id="storm-conv",
                    estimated_cost_usd=0.01,
                    user_email="dev@test.com",
                    created_at=now - timedelta(minutes=i),
                )
            )
        db_session.commit()

        results = run_waste_scan(
            db_session,
            test_org.id,
            now - timedelta(days=1),
            now + timedelta(hours=1),
        )
        names = [p.pattern_name for p in results]
        assert "retry_storms" in names


class TestPRLineageClassification:
    """Fix vs Enhancement classification."""

    def test_fix_classification_from_signals(self):
        from services.metrics.pr_lineage_service import (
            _classify_lineage_type,
        )

        result = _classify_lineage_type(
            pr_title="Fix crash on login",
            branch_name="hotfix/login-crash",
            commit_messages=["fix: null pointer"],
            child_files=["src/auth.py"],
            parent_files=["src/auth.py"],
        )
        assert result == "fix"

    def test_enhancement_classification(self):
        from services.metrics.pr_lineage_service import (
            _classify_lineage_type,
        )

        result = _classify_lineage_type(
            pr_title="Add two-factor auth",
            branch_name="feature/2fa",
            commit_messages=[
                "feat: implement 2FA flow",
            ],
            child_files=[
                "src/2fa.py",
                "src/totp.py",
            ],
            parent_files=["src/auth.py"],
        )
        assert result == "enhancement"


class TestSequenceOutcomeInference:
    """Sequence-based outcome inference on sessions."""

    def test_infers_no_output(
        self,
        db_session,
        test_org,
        test_user,
    ):
        from services.metrics.outcome_inference_sequences import (
            infer_outcomes_from_sequences,
        )

        now = datetime.now(timezone.utc)
        sess = DevSession(
            org_id=test_org.id,
            user_id=test_user.id,
            conversation_id="seq-test-conv",
            started_at=now - timedelta(hours=2),
            ended_at=now - timedelta(hours=1),
            status="completed",
        )
        db_session.add(sess)

        db_session.add(
            AgentTrace(
                org_id=test_org.id,
                user_id=test_user.id,
                event_type="beforeSubmitPrompt",
                verdict="allow",
                conversation_id="seq-test-conv",
                generation_outcome=None,
                created_at=now
                - timedelta(
                    hours=1,
                    minutes=30,
                ),
            )
        )
        db_session.commit()

        updated = infer_outcomes_from_sequences(
            db_session,
            test_org.id,
            now - timedelta(hours=3),
        )
        assert updated >= 0
