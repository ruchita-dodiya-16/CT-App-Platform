"""Assembler strategies — one per wired surface (V1 + addendum)."""

from brain_assembler.strategies.agent_verify import build as build_agent_verify
from brain_assembler.strategies.change_view import build as build_change_view
from brain_assembler.strategies.compliance_evidence import (
    build as build_compliance_evidence,
)
from brain_assembler.strategies.governance import build as build_governance
from brain_assembler.strategies.ide_guidance import build as build_ide_guidance
from brain_assembler.strategies.phase3_drift import build as build_phase3_drift
from brain_assembler.strategies.pr_review import build as build_pr_review
from brain_assembler.strategies.slack_qa import build as build_slack_qa

REGISTRY = {
    "pr_review": build_pr_review,
    "ide_guidance": build_ide_guidance,
    "phase3_drift": build_phase3_drift,
    "governance": build_governance,
    "slack_qa": build_slack_qa,
    "change_view": build_change_view,
    "agent_verify": build_agent_verify,
    "compliance_evidence": build_compliance_evidence,
}

__all__ = ["REGISTRY"]
