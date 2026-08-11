"""
Validate code/diff against loaded org + project rules (Phase 5).
"""

from __future__ import annotations

from policy_intelligence.rule_selector import select_relevant_rules
from policy_intelligence.rules_schema import IntentOutput, ValidationOutput
from policy_intelligence.validation_agent import run_validation_agent
from policy_intelligence.validation_output_builder import build_validation_output
from policy_intelligence.workspace_manager import org_rules_path, project_rules_path
from policy_intelligence.yaml_store import load_rules


def validate_code_against_rules(
    code_or_diff: str,
    org_id: str,
    project_id: str,
    *,
    intent_hint: str | None = None,
    cwd: str | None = None,
    model: str | None = None,
) -> ValidationOutput:
    """
    Load rules, optionally narrow with a trivial intent bag, run ValidationAgent, build output.
    """
    org_path = org_rules_path(org_id)
    proj_path = project_rules_path(org_id, project_id)
    org_rules = load_rules(org_path) if org_path.is_file() else []
    proj_rules = load_rules(proj_path) if proj_path.is_file() else []
    intent = IntentOutput(intent=intent_hint or "general code change", entities=[], risk_areas=[])
    selected = select_relevant_rules(intent, org_rules, proj_rules, max_rules=40, min_score=0.0)
    ctx = [r.to_dict() for r in selected]
    raw = run_validation_agent(rules_context=ctx, code_or_diff=code_or_diff, cwd=cwd, model=model)
    return build_validation_output(raw)
