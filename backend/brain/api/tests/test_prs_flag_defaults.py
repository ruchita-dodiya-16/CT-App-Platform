from __future__ import annotations

import pytest

from brain_api.config import Settings


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, True),
        ("", True),
        ("undefined", True),
        ("null", True),
        ("true", True),
        ("false", False),
    ],
)
def test_brain_prs_flags_default_to_enabled_unless_false(monkeypatch, value, expected):
    names = [
        "BRAIN_READINESS_V2_ENABLED",
        "PRS_V2_ENABLED",
        "PRS_PROJECT_ROLLUP_ENABLED",
        "PRS_PROJECTION_ENABLED",
        "PRS_GATE_RECOMMENDATION_ENABLED",
        "PRS_BROKER_ENABLED",
        "PRS_SURFACE_UI_ENABLED",
        "PRS_SURFACE_PR_COMMENT_ENABLED",
        "PRS_SURFACE_SLACK_ENABLED",
        "PRS_SURFACE_CI_ENABLED",
        "PRS_SURFACE_MCP_ENABLED",
        "PRS_SIGNAL_SINK_ENABLED",
        "PRS_SIGNAL_PROJECTOR_ENABLED",
        "PRS_OUTCOME_JOINER_ENABLED",
        "PRS_ACTIVE_LEARNING_ENABLED",
        "PRS_WEIGHTS_CALIBRATION_ENABLED",
        "PRS_WEIGHTS_PROMOTION_ENABLED",
    ]
    for name in names:
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)

    settings = Settings(_env_file=None)

    assert settings.BRAIN_READINESS_V2_ENABLED is expected
    assert settings.PRS_V2_ENABLED is expected
    assert settings.PRS_PROJECT_ROLLUP_ENABLED is expected
    assert settings.PRS_PROJECTION_ENABLED is expected
    assert settings.PRS_GATE_RECOMMENDATION_ENABLED is expected
    assert settings.PRS_BROKER_ENABLED is expected
    assert settings.PRS_SURFACE_UI_ENABLED is expected
    assert settings.PRS_SURFACE_PR_COMMENT_ENABLED is expected
    assert settings.PRS_SURFACE_SLACK_ENABLED is expected
    assert settings.PRS_SURFACE_CI_ENABLED is expected
    assert settings.PRS_SURFACE_MCP_ENABLED is expected
    assert settings.PRS_SIGNAL_SINK_ENABLED is expected
    assert settings.PRS_SIGNAL_PROJECTOR_ENABLED is expected
    assert settings.PRS_OUTCOME_JOINER_ENABLED is expected
    assert settings.PRS_ACTIVE_LEARNING_ENABLED is expected
    assert settings.PRS_WEIGHTS_CALIBRATION_ENABLED is expected
    assert settings.PRS_WEIGHTS_PROMOTION_ENABLED is expected
