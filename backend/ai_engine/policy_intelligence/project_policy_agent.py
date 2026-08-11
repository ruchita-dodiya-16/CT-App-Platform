"""
ProjectPolicyAgent runner (Phase 3). Intelligence only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from policy_intelligence.agent_json import run_json_agent


def _read_text_files(paths: list[str | Path], cap_chars: int = 120_000) -> str:
    chunks: list[str] = []
    n = 0
    for p in paths:
        path = Path(p)
        if not path.is_file():
            continue
        try:
            t = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if n + len(t) > cap_chars:
            t = t[: cap_chars - n]
        chunks.append(f"## FILE {path.name}\n{t}")
        n += len(t)
        if n >= cap_chars:
            break
    return "\n\n".join(chunks)


def run_project_policy_agent(
    *,
    project_docs_text: str,
    runtime_configs_text: str = "",
    repo_signals_text: str = "",
    org_id: str = "",
    project_id: str = "",
    cwd: str | None = None,
    model: str | None = None,
) -> list[dict[str, Any]]:
    payload = {
        "org_id": org_id,
        "project_id": project_id,
        "project_docs": project_docs_text[:200_000],
        "runtime_configs": runtime_configs_text[:80_000],
        "repo_signals": repo_signals_text[:80_000],
    }
    user_message = json.dumps(payload, indent=2)
    data = run_json_agent(
        agent_key="project_policy",
        user_message=user_message,
        cwd=cwd,
        model=model,
    )
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise ValueError("Project policy agent output missing 'rules' list")
    return [r for r in rules if isinstance(r, dict)]


def collect_project_inputs_from_workspace(
    org_id: str,
    project_id: str,
    *,
    uploaded_glob: str = "**/*",
) -> tuple[str, str, str]:
    """
    Load text from ``uploaded_project_docs`` and ``runtime_configs`` under workspace.
    """
    from policy_intelligence.workspace_manager import ensure_project_workspace

    root = ensure_project_workspace(org_id, project_id)
    docs_dir = root / "uploaded_project_docs"
    cfg_dir = root / "runtime_configs"
    doc_paths = list(docs_dir.glob(uploaded_glob)) if docs_dir.is_dir() else []
    doc_paths = [p for p in doc_paths if p.is_file()][:200]
    cfg_paths = list(cfg_dir.glob("**/*")) if cfg_dir.is_dir() else []
    cfg_paths = [p for p in cfg_paths if p.is_file()][:100]
    docs_text = _read_text_files(doc_paths)
    cfg_text = _read_text_files(cfg_paths)
    return docs_text, cfg_text, ""
