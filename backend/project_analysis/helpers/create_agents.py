"""
Project Analysis agents: definitions are fully sourced from agent_helpers.

Each agent's description and prompt are the complete behavioral contracts from
backend/project_analysis/agent_helpers/, including:
- Role, pipeline stage, and separation of concerns
- System prompt (objective, inputs, tools, evidence, output rules)
- Output schema (strict, schema_version, required/optional fields, ordering)
- Reasoning instructions and tool usage constraints

No contract content is duplicated here; create_agents only wires the imported
description and prompt into AgentSpec.

Production mode (PROJECT_ANALYSIS_PARITY_MODE=0, default):
  All 7 specialists active. Model aliases come from threat_specialist_models:
      agent_reasoner (Sonnet): untrusted_input_flow, authorization_invariant, dangerous_capability
      agent_fast     (Haiku):  runtime_exposure, state_machine, ai_surface, integrity_boundary
  Supervisor (threat_modeler) and Verification Engine remain on agent_reasoner / verifier.
  Override per-specialist via THREAT_SPECIALIST_MODEL_OVERRIDES (see threat_specialist_models.py).

Parity mode (PROJECT_ANALYSIS_PARITY_MODE=1):
  Reverts to old Claude Agent SDK model assignments for benchmarking.
  Only 5 specialists are registered; integrity_boundary and dangerous_capability are disabled.
  Model aliases still resolved via threat_specialist_models._PARITY_DEFAULTS.
"""

import os

from ai_runtime.schemas import AgentSpec
from project_analysis.agent_helpers.architecture import architecture_description, architecture_prompt
from project_analysis.agent_helpers.meta_orchestrator import meta_orchestrator_description, meta_orchestrator_prompt
from project_analysis.agent_helpers.pr_analysis import (
    diff_structural_impact_description,
    diff_structural_impact_prompt,
    pr_diff_analysis_description,
    pr_diff_analysis_prompt,
    runtime_config_impact_description,
    runtime_config_impact_prompt,
    severity_reevaluation_description,
    severity_reevaluation_prompt,
    threat_impact_analysis_description,
    threat_impact_analysis_prompt,
)
from project_analysis.agent_helpers.runtime_configuration import (
    runtime_configuration_description,
    runtime_configuration_prompt,
)
from project_analysis.agent_helpers.threat_modeler import (
    ai_surface_description,
    ai_surface_prompt,
    authorization_invariant_description,
    authorization_invariant_prompt,
    dangerous_capability_description,
    dangerous_capability_prompt,
    integrity_boundary_description,
    integrity_boundary_prompt,
    runtime_exposure_description,
    runtime_exposure_prompt,
    state_machine_description,
    state_machine_prompt,
    threat_modeler_description,
    threat_modeler_prompt,
    untrusted_input_flow_description,
    untrusted_input_flow_prompt,
)
from project_analysis.agent_helpers.verification_engine import (
    verification_engine_description,
    verification_engine_prompt,
)
from project_analysis.threat_specialist_models import get_threat_specialist_model_alias


def create_pr_analysis_agents() -> dict[str, AgentSpec]:
    """Creates the PR analysis agent set: one orchestrator + four sub-agents."""
    return {
        "pr_diff_analysis": AgentSpec(
            name="pr_diff_analysis",
            description=pr_diff_analysis_description,
            prompt=pr_diff_analysis_prompt,
            tools=["Read", "Glob", "Grep", "Task"],
            model_alias="agent_reasoner",
        ),
        "diff_structural_impact": AgentSpec(
            name="diff_structural_impact",
            description=diff_structural_impact_description,
            prompt=diff_structural_impact_prompt,
            tools=["Read", "Glob", "Grep"],
            model_alias="agent_reasoner",
        ),
        "threat_impact_analysis": AgentSpec(
            name="threat_impact_analysis",
            description=threat_impact_analysis_description,
            prompt=threat_impact_analysis_prompt,
            tools=["Read", "Glob", "Grep"],
            model_alias="agent_reasoner",
        ),
        "runtime_config_impact": AgentSpec(
            name="runtime_config_impact",
            description=runtime_config_impact_description,
            prompt=runtime_config_impact_prompt,
            tools=["Read", "Glob", "Grep"],
            model_alias="agent_reasoner",
        ),
        "severity_reevaluation": AgentSpec(
            name="severity_reevaluation",
            description=severity_reevaluation_description,
            prompt=severity_reevaluation_prompt,
            tools=["Read", "Glob", "Grep"],
            model_alias="agent_reasoner",
        ),
    }


def create_project_analysis_agents() -> dict[str, AgentSpec]:
    """
    Creates a project analysis agent set.
    """
    # Read parity mode per-call so monkeypatching works in tests and dotenv loading
    # (e.g. meta_orchestrator_agent.load_dotenv()) does not pollute module-level state.
    _PARITY_MODE: bool = os.getenv("PROJECT_ANALYSIS_PARITY_MODE", "0").strip().lower() in ("1", "true", "yes")

    # VFS tools used by all agents that need to read repo source code.
    # Read/Glob/Grep remain for workspace-local files (analysis/, inputs/, runtime_configs/).
    # vfs_* tools provide zero-clone repo access via VCSContentService.
    _VFS_TOOLS = [
        "vfs_list_repos",
        "vfs_get_repo_info",
        "vfs_glob",
        "vfs_list_directory",
        "vfs_read_file",
        "vfs_read_files_batch",
        "vfs_grep",
    ]

    agents = {
        # master agent-1: Meta Orchestrator
        "meta_orchestrator": AgentSpec(
            name="meta_orchestrator",
            description=meta_orchestrator_description,
            prompt=meta_orchestrator_prompt,
            tools=["Read", "Glob", "Grep"],
            model_alias="agent_reasoner",
        ),
        # agent-2: Architecture
        "architecture": AgentSpec(
            name="architecture",
            description=architecture_description,
            prompt=architecture_prompt,
            tools=[
                "Read",
                "Glob",
                "Grep",
                *_VFS_TOOLS,
                "mcp__patools__save_analysis_artifact",
                "mcp__patools__validate_mermaid_diagram",
                "mcp__patools__list_analysis_outputs",
                "mcp__patools__list_project_workspace",
            ],
            model_alias="agent_reasoner",
        ),
        # agent-3: Runtime Configuration
        "runtime-configuration": AgentSpec(
            name="runtime-configuration",
            description=runtime_configuration_description,
            prompt=runtime_configuration_prompt,
            tools=["Read", "Glob", "Grep", *_VFS_TOOLS, "mcp__patools__list_project_workspace"],
            model_alias="agent_fast",
        ),
        # agent-4: Threat Modeler (with sub-agent delegation via Task)
        "threat_modeler": AgentSpec(
            name="threat_modeler",
            description=threat_modeler_description,
            prompt=threat_modeler_prompt,
            tools=[
                "Read",
                "Glob",
                "Grep",
                *_VFS_TOOLS,
                "Task",
                "mcp__patools__save_analysis_artifact",
                "mcp__patools__list_analysis_outputs",
                "mcp__patools__list_project_workspace",
            ],
            model_alias="agent_reasoner",
        ),
        # sub-agent-1: UntrustedInputFlow
        "untrusted_input_flow": AgentSpec(
            name="untrusted_input_flow",
            description=untrusted_input_flow_description,
            prompt=untrusted_input_flow_prompt,
            tools=["Read", "Glob", "Grep", *_VFS_TOOLS, "mcp__patools__list_project_workspace"],
            model_alias=get_threat_specialist_model_alias("untrusted_input_flow"),
        ),
        # sub-agent-2: AuthorizationInvariant
        "authorization_invariant": AgentSpec(
            name="authorization_invariant",
            description=authorization_invariant_description,
            prompt=authorization_invariant_prompt,
            tools=["Read", "Glob", "Grep", *_VFS_TOOLS, "mcp__patools__list_project_workspace"],
            model_alias=get_threat_specialist_model_alias("authorization_invariant"),
        ),
        # sub-agent-3: RuntimeExposure
        "runtime_exposure": AgentSpec(
            name="runtime_exposure",
            description=runtime_exposure_description,
            prompt=runtime_exposure_prompt,
            tools=["Read", "Glob", "Grep", *_VFS_TOOLS, "mcp__patools__list_project_workspace"],
            model_alias=get_threat_specialist_model_alias("runtime_exposure"),
        ),
        # sub-agent-4: StateMachine
        "state_machine": AgentSpec(
            name="state_machine",
            description=state_machine_description,
            prompt=state_machine_prompt,
            tools=["Read", "Glob", "Grep", *_VFS_TOOLS, "mcp__patools__list_project_workspace"],
            model_alias=get_threat_specialist_model_alias("state_machine"),
        ),
        # sub-agent-5: AISurface
        "ai_surface": AgentSpec(
            name="ai_surface",
            description=ai_surface_description,
            prompt=ai_surface_prompt,
            tools=["Read", "Glob", "Grep", *_VFS_TOOLS, "mcp__patools__list_project_workspace"],
            model_alias=get_threat_specialist_model_alias("ai_surface"),
        ),
        # sub-agent-6: IntegrityBoundary (disabled in parity mode for old-SDK comparison)
        **(
            {}
            if _PARITY_MODE
            else {
                "integrity_boundary": AgentSpec(
                    name="integrity_boundary",
                    description=integrity_boundary_description,
                    prompt=integrity_boundary_prompt,
                    tools=["Read", "Glob", "Grep", *_VFS_TOOLS, "mcp__patools__list_project_workspace"],
                    model_alias=get_threat_specialist_model_alias("integrity_boundary"),
                )
            }
        ),
        # sub-agent-7: DangerousCapability (disabled in parity mode for old-SDK comparison)
        **(
            {}
            if _PARITY_MODE
            else {
                "dangerous_capability": AgentSpec(
                    name="dangerous_capability",
                    description=dangerous_capability_description,
                    prompt=dangerous_capability_prompt,
                    tools=["Read", "Glob", "Grep", *_VFS_TOOLS, "mcp__patools__list_project_workspace"],
                    model_alias=get_threat_specialist_model_alias("dangerous_capability"),
                )
            }
        ),
    }

    # agent-5: Verification Engine (always included)
    agents["verification-engine"] = AgentSpec(
        name="verification-engine",
        description=verification_engine_description,
        prompt=verification_engine_prompt,
        tools=[
            "Read",
            "Glob",
            "Grep",
            *_VFS_TOOLS,
            "mcp__patools__save_analysis_artifact",
            "mcp__patools__list_analysis_outputs",
            "mcp__patools__list_project_workspace",
        ],
        model_alias="verifier",
    )

    return agents
