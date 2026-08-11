"""
Constants for Project Analysis isolated pipeline.
"""

from __future__ import annotations

import os
from typing import Final

PROJECT_ANALYSIS_AGENT_TYPE: Final[str] = "project_analysis"

# Dedicated workspace root: project_workspace/{project_id}/repos/
PROJECT_WORKSPACE_DIRNAME: Final[str] = "project_workspace"

# Stage names (ordered).
STAGE_CLONE_REPOS: Final[str] = "clone_repos"
STAGE_INIT_WORKSPACE: Final[str] = "init_workspace"
STAGE_META_ORCHESTRATOR: Final[str] = "meta_orchestrator"
STAGE_ARCHITECTURE: Final[str] = "architecture"
STAGE_THREAT_SUPERVISOR: Final[str] = "threat_supervisor"
STAGE_SUB_AGENTS: Final[str] = "sub_agents"
STAGE_VERIFICATION: Final[str] = "verification"
STAGE_DETERMINISTIC_POSTPROCESS: Final[str] = "deterministic_postprocess"
STAGE_SAVE_RESULTS: Final[str] = "save_results"
STAGE_COMPLETE: Final[str] = "complete"

PROJECT_ANALYSIS_STAGES: Final[list[str]] = [
    STAGE_CLONE_REPOS,
    STAGE_INIT_WORKSPACE,
    STAGE_META_ORCHESTRATOR,
    STAGE_ARCHITECTURE,
    STAGE_THREAT_SUPERVISOR,
    STAGE_SUB_AGENTS,
    STAGE_VERIFICATION,
    STAGE_DETERMINISTIC_POSTPROCESS,
    STAGE_SAVE_RESULTS,
    STAGE_COMPLETE,
]

STAGE_ERROR_CODES: Final[dict[str, str]] = {
    STAGE_CLONE_REPOS: "PA_CLONE_FAILED",
    STAGE_INIT_WORKSPACE: "PA_WORKSPACE_INIT_FAILED",
    STAGE_META_ORCHESTRATOR: "PA_META_FAILED",
    STAGE_ARCHITECTURE: "PA_ARCHITECTURE_FAILED",
    STAGE_THREAT_SUPERVISOR: "PA_SUPERVISOR_FAILED",
    STAGE_SUB_AGENTS: "PA_SUB_AGENT_FAILED",
    STAGE_VERIFICATION: "PA_VERIFIER_FAILED",
    STAGE_DETERMINISTIC_POSTPROCESS: "PA_POSTPROCESS_FAILED",
    STAGE_SAVE_RESULTS: "PA_SAVE_FAILED",
}

SEVERITY_SCORE_MAP: Final[dict[str, int]] = {
    "critical": 5,
    "high": 4,
    "medium": 3,
    "low": 2,
    "info": 1,
}

# Maximum findings passed to the Verification Engine per run.
# Keeping this low lets the verifier do deep evidence reads on every finding
# rather than skimming a large list. The aggregation stage is responsible for
# prioritizing by severity before this cap is applied.
#
# Parity mode (MAX_FINDINGS_PARITY_OVERRIDE env):
#   Old SDK had no cap; set MAX_FINDINGS_PARITY_OVERRIDE=1000 to match SDK behavior.
#   When the env var is set, it overrides this constant.
_max_findings_env = os.getenv("MAX_FINDINGS_PARITY_OVERRIDE", "").strip()
MAX_FINDINGS_PRE_VERIFICATION: Final[int] = int(_max_findings_env) if _max_findings_env.isdigit() else 60

SUB_AGENT_CATEGORY_CAPS: Final[dict[str, int]] = {
    "injection": 80,
    "auth_access_control": 70,
    "data_exposure": 70,
    "ssrf_network": 50,
    "deserialization": 50,
    "dependency_risk": 60,
    "misconfiguration": 60,
    "integrity_boundary": 60,
    "state_machine": 50,
    "dangerous_capability": 60,
    "runtime_exposure": 60,
}

# Only these files are saved in project_workspace/<project_id>/analysis/
ANALYSIS_ARTIFACT_FILENAMES: Final[tuple[str, ...]] = (
    "architecture.mmd",
    "threat_model.json",
    "validated_deduplicated_threat_model.json",
    "pr_analysis_threat_model.json",
)

# Meta-orchestrator pipeline: required artifacts (no PR artifact)
META_ORCHESTRATOR_ARTIFACT_FILENAMES: Final[tuple[str, ...]] = (
    "architecture.mmd",
    "threat_model.json",
    "validated_deduplicated_threat_model.json",
)

# Per-stage expectations for list_analysis_outputs (avoids false warnings before later stages run).
ARCHITECTURE_STAGE_ARTIFACT_FILENAMES: Final[tuple[str, ...]] = ("architecture.mmd",)
THREAT_MODELER_STAGE_ARTIFACT_FILENAMES: Final[tuple[str, ...]] = (
    "architecture.mmd",
    "threat_model.json",
)
# Verification stage checks the full pipeline output set (same as meta-orchestrator).
VERIFICATION_STAGE_ARTIFACT_FILENAMES: Final[tuple[str, ...]] = META_ORCHESTRATOR_ARTIFACT_FILENAMES

# Set on the process during each pipeline stage so MCP list_analysis_outputs scopes checks.
PROJECT_ANALYSIS_PIPELINE_STAGE_ENV: Final[str] = "PROJECT_ANALYSIS_PIPELINE_STAGE"

# Written by platform tasks (SCA baseline, scanner, autofix) — not agent-owned, but allowed in analysis/
PLATFORM_ANALYSIS_AUX_ARTIFACT_FILENAMES: Final[tuple[str, ...]] = (
    "autofix_results.json",
    "dependencies.json",
    "unified_findings.json",
)

# PR analysis artifact (same schema as threat_model.json)
PR_ANALYSIS_ARTIFACT_FILENAME: Final[str] = "pr_analysis_threat_model.json"

# Non-agent files that may already exist in analysis/ from baseline SCA, scanner stage, autofix, or PR runs.
ANALYSIS_FOLDER_AUXILIARY_FILENAMES: Final[tuple[str, ...]] = (
    "autofix_results.json",
    "dependencies.json",
    "unified_findings.json",  # written by scanner_stage (parallel with meta-orchestrator agents)
    "analysis_run_metadata.json",  # written by analysis_quality.summarize_and_persist()
    PR_ANALYSIS_ARTIFACT_FILENAME,
)


def analysis_folder_allowed_filenames() -> frozenset[str]:
    """Filenames permitted in project_workspace/<id>/analysis/ during validation."""
    return frozenset((*META_ORCHESTRATOR_ARTIFACT_FILENAMES, *ANALYSIS_FOLDER_AUXILIARY_FILENAMES))


# Subdirectories under analysis/ created by platform stages (not agent-owned artifacts).
ANALYSIS_FOLDER_ALLOWED_DIRS: Final[frozenset[str]] = frozenset(
    {
        "scanner_findings",
        "runtime_config_cache",  # Stage-1 RuntimeConfigCache (pipeline_stages.run_runtime_config_stage)
    }
)


# Instruction for all agents: file_path in findings must use this format (output only).
FILE_PATH_INSTRUCTION: Final[str] = (
    "In all agent outputs, every threat-model file path must be relative to the repo root and use the exact form "
    "<repo_name>/codebase/<path_inside_repo>, for example auth-service/codebase/src/routes/auth.js. "
    "This format is for agent output only. Never use absolute filesystem paths."
)

# Instruction for findings locations[].lines: frontend and results API compatibility.
LOCATION_LINES_INSTRUCTION: Final[str] = (
    "In threat-model and deterministic findings, each location's 'lines' field must be either (a) a string in "
    "'start-end' form (e.g. '24-24' or '11-18'), or (b) an object { \"start\": <number>, \"end\": <number> }. "
    "The results page uses this for display and for stable keys; do not emit raw line numbers or other formats "
    "that would break frontend display or cause duplicate keys."
)

WORKSPACE_WRITE_INSTRUCTION: Final[str] = (
    "All agent-created files, scratch files, temporary files, notes, and shell outputs must be created only under "
    "the configured project workspace root `project_workspace/<project_id>/` and therefore within the current "
    "working directory (`cwd`). Never create or write files in `/tmp`, `/var/tmp`, or any absolute path outside "
    "the project workspace. If temporary storage is needed, create it inside the project workspace root or a "
    "subdirectory of `cwd`."
)

# ---------------------------------------------------------------------------
# Runtime flag documentation (no logic here — see pipeline_stages.py and
# ai_runtime/langgraph_runtime.py for actual defaults)
# ---------------------------------------------------------------------------
# THREAT_MODELER_PHASE_3:     "off" (default) | "on" | "auto"
#   Controls coverage gap analysis pass in Stage 3.  "off" saves ~$0.30–$0.60
#   per run; "on" forces it regardless of mode; "auto" disables in parity mode.
#
# THREAT_SPECIALIST_MAX_PARALLEL: integer, default 7 (all specialists); set 4 to reduce burst cost
#   Maximum concurrent threat specialist sub-agents.  Lowering prevents
#   simultaneous timeouts and cost spikes; raising increases parallelism.
#   Set to 0 for unbounded (old behavior).
#
# THREAT_SPECIALIST_MODEL_OVERRIDES: comma-separated key=alias pairs
#   Override per-specialist model alias.  Only "agent_reasoner" and "agent_fast"
#   are accepted values.  Example:
#     runtime_exposure=agent_reasoner,state_machine=agent_reasoner
