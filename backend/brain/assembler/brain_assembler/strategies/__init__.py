"""Assembler strategies — one per wired surface (V1 + addendum + Layer 7 fusions)."""

from brain_assembler.strategies.agent_verify import build as build_agent_verify
from brain_assembler.strategies.change_view import build as build_change_view
from brain_assembler.strategies.compliance_evidence import (
    build as build_compliance_evidence,
)
from brain_assembler.strategies.design_history import build as build_design_history
from brain_assembler.strategies.expert_finder import build as build_expert_finder
from brain_assembler.strategies.governance import build as build_governance
from brain_assembler.strategies.ide_guidance import build as build_ide_guidance
from brain_assembler.strategies.incident_response import build as build_incident_response
from brain_assembler.strategies.org_context import build as build_org_context
from brain_assembler.strategies.phase3_drift import build as build_phase3_drift
from brain_assembler.strategies.pr_review import build as build_pr_review
from brain_assembler.strategies.pr_value import build as build_pr_value
from brain_assembler.strategies.readiness_explain import build as build_readiness_explain
from brain_assembler.strategies.readiness_preview import build as build_readiness_preview
from brain_assembler.strategies.ship_now import build as build_ship_now
from brain_assembler.strategies.slack_qa import build as build_slack_qa

REGISTRY = {
    "pr_review": build_pr_review,
    "ide_guidance": build_ide_guidance,
    "phase3_drift": build_phase3_drift,
    "governance": build_governance,
    "slack_qa": build_slack_qa,
    "change_view": build_change_view,
    "agent_verify": build_agent_verify,
    "readiness_preview": build_readiness_preview,
    "readiness_explain": build_readiness_explain,
    "compliance_evidence": build_compliance_evidence,
    # Layer 7 Ask-the-Brain fusion strategies (plan §4.7).
    "ship_now": build_ship_now,
    "design_history": build_design_history,
    "incident_response": build_incident_response,
    "expert_finder": build_expert_finder,
    "org_context": build_org_context,
    "pr_value": build_pr_value,
}

__all__ = ["REGISTRY"]
