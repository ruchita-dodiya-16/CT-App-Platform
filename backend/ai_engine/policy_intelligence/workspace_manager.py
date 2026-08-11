"""
Organisation workspace layout (Phase 1 / Milestone 1.1).

Base path: ``organization_workspace/`` under the process cwd, or
``ORG_WORKSPACE_ROOT``.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_ORG_ROOT = "organization_workspace"


def organisation_workspace_root() -> Path:
    return Path(os.getenv("ORG_WORKSPACE_ROOT", DEFAULT_ORG_ROOT)).resolve()


def ensure_org_workspace(org_id: str) -> Path:
    """
    Ensure org tree exists::

        <root>/<org_id>/uploaded_docs
        <root>/<org_id>/rules
        <root>/<org_id>/project_workspace
    """
    root = organisation_workspace_root()
    org = root / org_id
    (org / "uploaded_docs").mkdir(parents=True, exist_ok=True)
    (org / "rules").mkdir(parents=True, exist_ok=True)
    (org / "project_workspace").mkdir(parents=True, exist_ok=True)
    return org


def ensure_project_workspace(org_id: str, project_id: str) -> Path:
    """
    Ensure project subtree exists under org, including rules placeholder dirs.
    """
    org = ensure_org_workspace(org_id)
    proj = org / "project_workspace" / project_id
    for sub in (
        ".claude",
        "analysis",
        "repos",
        "runtime_configs",
        "uploaded_project_docs",
        "rules",
    ):
        (proj / sub).mkdir(parents=True, exist_ok=True)
    return proj


def org_rules_path(org_id: str) -> Path:
    return ensure_org_workspace(org_id) / "rules" / "org_rules.yaml"


def project_rules_path(org_id: str, project_id: str) -> Path:
    return ensure_project_workspace(org_id, project_id) / "rules" / "project_rules.yaml"
