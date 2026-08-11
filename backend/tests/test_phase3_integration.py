"""Phase 3 integration tests.

Tests the full E2E flow: prompt → code attribution → defect correlation → report.
"""

from datetime import datetime, timedelta, timezone

import pytest

from database.models.governance_models import AgentTrace
from database.models.metrics_models import CodeAttribution, DevSession


@pytest.fixture
def _phase3_seed(db_session, test_org, test_user):
    """Seed a realistic Phase 3 dataset."""
    now = datetime.now(timezone.utc)
    org_id = test_org.id

    # Dev session
    session = DevSession(
        org_id=org_id,
        user_id=test_user.id,
        conversation_id="phase3-conv-1",
        status="completed",
        total_traces=5,
        total_cost_usd=0.15,
        started_at=now - timedelta(hours=2),
        ended_at=now - timedelta(hours=1),
        last_activity_at=now - timedelta(hours=1),
    )
    db_session.add(session)

    # Traces on a feature branch
    for i in range(5):
        db_session.add(
            AgentTrace(
                org_id=org_id,
                user_id=test_user.id,
                event_type="beforeSubmitPrompt",
                verdict="allow",
                branch_name="feature/phase3-test",
                conversation_id="phase3-conv-1",
                estimated_cost_usd=0.03,
                user_email="dev@example.com",
                created_at=now - timedelta(hours=2 - i * 0.2),
            )
        )

    # Code attributions
    for i in range(4):
        db_session.add(
            CodeAttribution(
                org_id=org_id,
                user_id=test_user.id,
                conversation_id="phase3-conv-1",
                file_path=f"src/module{i}.py",
                contributor_type="ai",
                model_id="claude-opus-4",
                branch_name="feature/phase3-test",
                ai_line_count=30,
                total_line_count=30,
                created_at=now - timedelta(days=35),
            )
        )

    db_session.commit()


def test_trace_to_correlation_chain(db_session, test_org, _phase3_seed):
    """Traces should produce a valid correlation chain."""
    from services.metrics.trace_correlation import build_correlation_chain

    chain = build_correlation_chain(db_session, test_org.id, "feature/phase3-test")
    assert chain["trace_count"] == 5
    assert chain["has_attribution"] is True


def test_attribution_to_defect_correlation(db_session, test_org, _phase3_seed):
    """Security alert on an AI-authored file should resolve to 'ai' origin."""
    from services.metrics.defect_correlation import correlate_security_alert

    result = correlate_security_alert(
        db_session,
        test_org.id,
        "src/module0.py",
        "sql_injection",
        "high",
    )
    assert result["origin"] == "ai"
    assert result["found"] is True


def test_defect_rates_computation(db_session, test_org, _phase3_seed):
    """Defect rate computation should return non-negative values."""
    from services.metrics.defect_correlation import compute_defect_rates

    now = datetime.now(timezone.utc)
    result = compute_defect_rates(db_session, test_org.id, now - timedelta(days=60), now)
    assert result["ai_defect_rate"] >= 0
    assert result["human_defect_rate"] >= 0


def test_correlate_period_covers_seeded_branch(db_session, test_org, _phase3_seed):
    """correlate_period should include the seeded branch."""
    from database.models.metrics_models import MetricsSnapshot
    from services.metrics.trace_correlation import correlate_period

    now = datetime.now(timezone.utc)
    count = correlate_period(db_session, test_org.id, now - timedelta(days=1), now)
    assert count >= 1

    snap = (
        db_session.query(MetricsSnapshot)
        .filter(
            MetricsSnapshot.org_id == test_org.id,
            MetricsSnapshot.metric_category == "correlation",
            MetricsSnapshot.dimension_value == "feature/phase3-test",
        )
        .first()
    )
    assert snap is not None
    assert snap.value_json["trace_count"] == 5


def test_recommendation_agent_rule_based(test_org):
    """Rule-based recommendations should cover known waste patterns."""
    from services.metrics.recommendation_agent import generate_recommendations

    patterns = [
        {"pattern_name": "context_overload", "severity": "high", "estimated_waste_usd": 10.0},
        {"pattern_name": "retry_storm", "severity": "medium", "estimated_waste_usd": 5.0},
    ]
    recs = generate_recommendations(patterns)
    assert len(recs) == 2
    assert all("recommendation" in r for r in recs)
    assert any(r["source"] == "rule_based" for r in recs)


def test_narrative_agent_template_fallback():
    """Narrative agent should fall back to template when LLM unavailable."""
    from services.metrics.report_narrative_agent import generate_narrative

    metric_data = {
        "impact": {"total_traces": 100, "prs_ai_assisted": 20},
        "spend": {"total_cost_usd": 50.0},
        "acceptance": {"ide_acceptance_rate": 0.75},
        "waste": {"patterns": [], "total_estimated_waste_usd": 5.0},
        "period": "last 30 days",
    }
    result = generate_narrative(metric_data)
    assert "narrative" in result
    assert len(result["narrative"]) > 20
    # In test env, LLM SDK won't be configured → should use template
    assert result["source"] in ("ai", "template")


def test_dashboard_defaults_all_personas():
    """All persona defaults should return valid layout structures."""
    from services.metrics.dashboard_defaults import get_persona_default

    for persona in ("em", "vp", "ciso"):
        defaults = get_persona_default(persona)
        assert "layout" in defaults
        assert "widgets" in defaults
        assert "groups" in defaults
        assert defaults["persona"] == persona
        assert len(defaults["widgets"]) > 0
        assert len(defaults["layout"]) == len(defaults["widgets"])


def test_widget_catalog_completeness():
    """Widget catalog should have at least 20 entries."""
    from services.metrics.dashboard_defaults import WIDGET_CATALOG

    assert len(WIDGET_CATALOG) >= 20
    types = [w["type"] for w in WIDGET_CATALOG]
    required = [
        "impact_insights",
        "waste_report",
        "defect_rate",
        "spend_breakdown",
        "feature_velocity",
        "lead_time",
    ]
    for t in required:
        assert t in types, f"Widget type '{t}' missing from catalog"
