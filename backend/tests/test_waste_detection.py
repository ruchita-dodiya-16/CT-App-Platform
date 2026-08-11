"""Tests for waste_detection.py -- 8 anti-pattern detectors."""

from datetime import datetime, timedelta, timezone

import pytest

from database.models.governance_models import AgentTrace
from database.models.metrics_models import DevSession, PRLineage


@pytest.fixture
def waste_org(db_session, test_user, test_org):
    """Seed org with data exhibiting waste patterns."""
    now = datetime.now(timezone.utc)
    org_id = test_org.id

    for i in range(5):
        t = AgentTrace(
            org_id=org_id,
            user_id=test_user.id,
            event_type="beforeSubmitPrompt",
            verdict="allow",
            prompt_hash="same_hash_abc",
            conversation_id="conv-retry-storm",
            estimated_cost_usd=0.02,
            user_email="dev@example.com",
            created_at=now - timedelta(minutes=i),
        )
        db_session.add(t)

    for i in range(3):
        t = AgentTrace(
            org_id=org_id,
            user_id=test_user.id,
            event_type="afterFileEdit",
            verdict="allow",
            input_tokens=150_000,
            output_tokens=200,
            estimated_cost_usd=0.50,
            user_email="dev@example.com",
            created_at=now - timedelta(hours=i),
        )
        db_session.add(t)

    for i in range(6):
        t = AgentTrace(
            org_id=org_id,
            user_id=test_user.id,
            event_type="beforeSubmitPrompt",
            verdict="allow",
            model_id="claude-opus-4",
            prompt_complexity="simple",
            estimated_cost_usd=0.10,
            created_at=now - timedelta(hours=i),
        )
        db_session.add(t)

    db_session.commit()
    return {
        "org_id": org_id,
        "period_start": now - timedelta(days=1),
        "period_end": now + timedelta(hours=1),
    }


class TestRetryStorms:
    def test_detects_3_plus_same_prompt_hash(
        self,
        db_session,
        waste_org,
    ):
        from services.metrics.waste_detection import (
            detect_retry_storms,
        )

        result = detect_retry_storms(
            db_session,
            waste_org["org_id"],
            waste_org["period_start"],
            waste_org["period_end"],
        )
        assert result is not None
        assert result.pattern_name == "retry_storms"
        assert result.severity == "high"


class TestContextOverflow:
    def test_detects_high_input_low_output(
        self,
        db_session,
        waste_org,
    ):
        from services.metrics.waste_detection import (
            detect_context_overflow,
        )

        result = detect_context_overflow(
            db_session,
            waste_org["org_id"],
            waste_org["period_start"],
            waste_org["period_end"],
        )
        assert result is not None
        assert result.pattern_name == "context_overflow"


class TestModelOverkill:
    def test_flags_opus_for_simple_tasks(
        self,
        db_session,
        waste_org,
    ):
        from services.metrics.waste_detection import (
            detect_model_overkill,
        )

        result = detect_model_overkill(
            db_session,
            waste_org["org_id"],
            waste_org["period_start"],
            waste_org["period_end"],
        )
        assert result is not None
        assert result.pattern_name == "model_overkill"


class TestWasteScan:
    def test_runs_all_8_detectors(
        self,
        db_session,
        waste_org,
    ):
        from services.metrics.waste_detection import (
            run_waste_scan,
        )

        results = run_waste_scan(
            db_session,
            waste_org["org_id"],
            waste_org["period_start"],
            waste_org["period_end"],
        )
        assert isinstance(results, list)
        assert len(results) >= 1

    def test_sorts_by_severity(
        self,
        db_session,
        waste_org,
    ):
        from services.metrics.waste_detection import (
            run_waste_scan,
        )

        results = run_waste_scan(
            db_session,
            waste_org["org_id"],
            waste_org["period_start"],
            waste_org["period_end"],
        )
        if len(results) >= 2:
            order = {"high": 0, "medium": 1, "low": 2}
            for i in range(len(results) - 1):
                assert order.get(
                    results[i].severity,
                    99,
                ) <= order.get(
                    results[i + 1].severity,
                    99,
                )

    def test_returns_empty_for_clean_org(
        self,
        db_session,
        test_org,
    ):
        from services.metrics.waste_detection import (
            run_waste_scan,
        )

        now = datetime.now(timezone.utc)
        results = run_waste_scan(
            db_session,
            test_org.id,
            now - timedelta(days=1),
            now,
        )
        assert results == []
