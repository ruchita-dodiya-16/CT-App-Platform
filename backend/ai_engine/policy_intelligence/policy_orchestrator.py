"""
Phase 6 — thin integration facade (optional entrypoints).

Does not replace ``meta_orchestrator_agent``; wires Policy + Intelligence services only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from policy_intelligence.guidance_service import build_guidance_payload_from_prompt
from policy_intelligence.policy_distillation_service import distill_org_rules_to_workspace
from policy_intelligence.post_generation_validation_service import run_post_generation_validation
from policy_intelligence.project_policy_service import distill_project_rules_to_workspace


def run_phase1_workspace(org_id: str, project_id: str) -> dict[str, str]:
    """Ensure org + project trees; return key paths."""
    from policy_intelligence.workspace_manager import (
        ensure_project_workspace,
        org_rules_path,
        project_rules_path,
    )

    ensure_project_workspace(org_id, project_id)
    return {
        "org_rules": str(org_rules_path(org_id)),
        "project_rules": str(project_rules_path(org_id, project_id)),
    }


def run_org_pipeline(
    org_id: str,
    documents: list[dict[str, Any]],
    **kwargs: Any,
) -> Path:
    return distill_org_rules_to_workspace(org_id, documents, **kwargs)


def run_project_pipeline(org_id: str, project_id: str, **kwargs: Any) -> Path:
    return distill_project_rules_to_workspace(org_id, project_id, **kwargs)


def run_pre_code_pipeline(
    user_prompt: str,
    org_id: str,
    project_id: str,
    **kwargs: Any,
):
    return build_guidance_payload_from_prompt(user_prompt, org_id, project_id, **kwargs)


def run_validation_pipeline(
    code_or_diff: str,
    org_id: str,
    project_id: str,
    **kwargs: Any,
):
    return run_post_generation_validation(
        code_or_diff=code_or_diff,
        org_id=org_id,
        project_id=project_id,
        **kwargs,
    )
