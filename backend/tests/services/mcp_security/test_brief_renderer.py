import pytest

from services.mcp_security.brief_renderer import BriefInput, render


def test_design_section_6_worked_example_brief():
    brief = BriefInput(
        task_types=["crud", "state_change"],
        stride_ai_letters=["E", "I"],
        trust_boundaries_crossed=["user→backend"],
        object_id_in_path=True,
        required_controls=["authn_dependency", "ownership_filter", "state_precondition", "audit_log_emit"],
        project_rules_must=[],
        defaults=[],
        e8_refs=[],
    )
    res = render(brief)
    assert "THREAT SURFACE" in res
    assert "REQUIRED CONTROLS" in res
    assert "PROJECT RULES" in res
    assert "DEFAULTS" in res
    assert "ownership_filter" in res
    assert "state_precondition" in res
    assert "audit_log_emit" in res
