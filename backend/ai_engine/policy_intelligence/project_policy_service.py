"""
Project rules orchestration (Phase 3).
"""

from __future__ import annotations

import logging
from pathlib import Path

from policy_intelligence.project_policy_agent import (
    collect_project_inputs_from_workspace,
    run_project_policy_agent,
)
from policy_intelligence.rule_merge_service import merge_and_deduplicate_rules, merge_with_existing
from policy_intelligence.workspace_manager import ensure_project_workspace, project_rules_path
from policy_intelligence.yaml_store import load_rules, save_rules

logger = logging.getLogger(__name__)


def distill_project_rules_to_workspace(
    org_id: str,
    project_id: str,
    *,
    merge_existing: bool = True,
    cwd: str | None = None,
    model: str | None = None,
    project_docs_text: str | None = None,
    runtime_configs_text: str | None = None,
    repo_signals_text: str | None = None,
) -> Path:
    ensure_project_workspace(org_id, project_id)
    out_path = project_rules_path(org_id, project_id)
    if project_docs_text is None:
        pd, rt, rs = collect_project_inputs_from_workspace(org_id, project_id)
        project_docs_text = pd
        runtime_configs_text = runtime_configs_text if runtime_configs_text is not None else rt
        repo_signals_text = repo_signals_text if repo_signals_text is not None else rs
    raw = run_project_policy_agent(
        project_docs_text=project_docs_text or "",
        runtime_configs_text=runtime_configs_text or "",
        repo_signals_text=repo_signals_text or "",
        org_id=org_id,
        project_id=project_id,
        cwd=cwd,
        model=model,
    )
    merged = merge_and_deduplicate_rules(raw)
    if merge_existing and out_path.is_file():
        try:
            existing = load_rules(out_path)
            merged = merge_with_existing(merged, existing)
        except Exception as e:
            logger.warning("Could not merge existing project rules: %s", e)
    save_rules(out_path, merged)
    logger.info("Wrote %d project rules to %s", len(merged), out_path)
    return out_path
