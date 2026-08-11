"""
Org-level policy distillation orchestration (Phase 2).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from policy_intelligence.policy_distiller_agent import run_policy_distiller_agent
from policy_intelligence.workspace_manager import ensure_org_workspace, org_rules_path

logger = logging.getLogger(__name__)


def distill_org_rules_to_workspace(
    org_id: str,
    documents: list[dict[str, Any]],
    *,
    merge_existing: bool = True,
    cwd: str | None = None,
    model: str | None = None,
) -> Path:
    """
    Run the distiller agent, which writes ``org_rules.yaml`` itself via tools.

    Returns path written.
    """
    ensure_org_workspace(org_id)
    out_path = org_rules_path(org_id)
    records = run_policy_distiller_agent(org_id, documents, cwd=cwd, model=model)
    logger.info(
        "Policy distillation complete org_id=%s path=%s rule_count=%s merge_existing=%s",
        org_id,
        out_path,
        len(records),
        merge_existing,
    )
    return out_path


def distill_org_rules_from_context_pack(
    org_id: str,
    context_pack_path: str | Path,
    **kwargs: Any,
) -> Path:
    """Convenience: build documents from context pack JSON then distill."""
    from policy_intelligence.context_pack_bridge import documents_from_context_pack_json

    docs = documents_from_context_pack_json(context_pack_path)
    return distill_org_rules_to_workspace(org_id, docs, **kwargs)
