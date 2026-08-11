"""
Deterministic pipeline stage runners.

Each function runs one stage of the project analysis pipeline using a fresh
agent_runtime session. This replaces the Meta Orchestrator LLM's role in
coordinating stages — Python sequences the stages instead of an LLM.

Stage order and parallelism:
  Stage 1 (Runtime Config) + Python manifest build → run in parallel
  Stage 2 (Architecture)                            → depends on Stage 1
  Stage 3 (Threat Modeler)                          → depends on Stage 2 + manifest
  Stage 4 (Verification)                            → depends on Stage 3

Per-stage timeouts (fast_mode / full_mode):
  Stage 1: 90 s  / 3 min
  Stage 2: 10 min / 15 min  (config-driven via PROJECT_ANALYSIS_ARCHITECTURE_*_SECONDS)
  Stage 3: 20 min / 25 min
  Stage 4: 6 min / 10 min
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

from project_analysis.canonical_schemas import THREAT_MODEL_FINDING_SCHEMA_PROMPT

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Runtime flags (see Jash_Migration/MODEL_PINS.md for full flag matrix)
# ---------------------------------------------------------------------------

# Phase 3 (coverage gap analysis): "on" forces it, "off" skips it (production default),
# "auto" defers to parity mode.  Phase 3 is disabled by default because it adds cost
# without consistently improving accuracy on typical projects.  Set
# THREAT_MODELER_PHASE_3=on or THREAT_MODELER_PHASE_3=auto to re-enable.
_THREAT_MODELER_PHASE_3: str = os.getenv("THREAT_MODELER_PHASE_3", "off").strip().lower()

# Parity mode is read per-call (not module-level) so that monkeypatching in tests works correctly
# and dotenv loading by meta_orchestrator_agent does not pollute the module-level cache.
# See _is_parity_mode() helper below.


def _is_parity_mode() -> bool:
    """Return True when PROJECT_ANALYSIS_PARITY_MODE=1 (benchmarking only)."""
    return os.getenv("PROJECT_ANALYSIS_PARITY_MODE", "0").strip().lower() in ("1", "true", "yes")


def _is_phase3_enabled() -> bool:
    """Return True unless Phase 3 is explicitly disabled or parity mode is active with 'auto'."""
    phase3_cfg = _THREAT_MODELER_PHASE_3
    return phase3_cfg == "on" or (phase3_cfg == "auto" and not _is_parity_mode())

# Per-stage timeouts in seconds
_TIMEOUTS_FAST: Dict[str, float] = {
    "runtime_config": 90.0,
    "architecture": 3 * 60,
    "threat_modeler": 20 * 60,  # was 13 min; extra budget for Phase 3 gap analysis + aggregation
    "verification": 6 * 60,  # was 5 min
}
_TIMEOUTS_FULL: Dict[str, float] = {
    "runtime_config": 3 * 60,
    "architecture": 5 * 60,
    "threat_modeler": 25 * 60,  # was 15 min
    "verification": 10 * 60,  # was 8 min
}


def _stage_timeout(stage: str, fast_mode: bool) -> float:
    return (_TIMEOUTS_FAST if fast_mode else _TIMEOUTS_FULL)[stage]


def _set_vfs_stage_deadline(project_id: int, deadline: float | None) -> None:
    """Bind cooperative VFS I/O deadline for agent tool calls in this stage."""
    from project_analysis.vfs_tools import set_vfs_project_deadline

    set_vfs_project_deadline(project_id, deadline)


def _repo_lines(cloned_repos: List[Dict[str, Any]]) -> str:
    return "\n".join(f"  - {r.get('full_name', '')} (path: {r.get('codebase_path', '')})" for r in (cloned_repos or []))


def _config_summary(runtime_configs: List[Dict[str, Any]]) -> str:
    if not runtime_configs:
        return "None"
    return ", ".join(str(c.get("config_name", c.get("id", ""))) for c in runtime_configs)


# ---------------------------------------------------------------------------
# Stage 1: Runtime Configuration
# ---------------------------------------------------------------------------


def _build_runtime_config_user_message(
    project_id: int,
    project_dir: str,
    cloned_repos: List[Dict[str, Any]],
    runtime_configs: List[Dict[str, Any]],
    org_id: Optional[int] = None,
) -> str:
    from project_analysis.workspace import runtime_config_root

    runtime_dir = str(runtime_config_root(project_id, org_id=org_id))
    return f"""Analyse the runtime configuration for project_id={project_id}.

## Repositories (access via VFS tools — repos are NOT cloned to disk)
{_repo_lines(cloned_repos)}

## Runtime configs available
- Runtime configs directory: {runtime_dir}
- Uploaded config names: {_config_summary(runtime_configs)}

## Source code access (zero-clone VFS)
Repos are NOT on disk. Use these VFS tools to read source files:
- **vfs_list_repos**(project_id={project_id}) — list available repos
- **vfs_glob**(project_id={project_id}, repo="owner/repo", pattern="**/*.env*") — find config files
- **vfs_list_directory**(project_id={project_id}, repo="owner/repo", path="") — browse repo
- **vfs_read_file**(project_id={project_id}, repo="owner/repo", path="docker-compose.yml") — read a file
- **vfs_read_files_batch**(project_id={project_id}, repo="owner/repo", paths=["f1","f2"]) — read multiple files

Use Read/Glob/Grep only for workspace-local paths (runtime_configs/, inputs/).

## Your task
Discover all runtime configuration in:
1. The runtime_configs directory (uploaded files — use Read/list_project_workspace)
2. Inside each repo using VFS tools (env files, docker-compose, Kubernetes manifests, CI/CD configs, etc.)

Produce a structured inventory of:
- Where configs are located (repo name + path)
- What services/components they configure
- Security-relevant settings (auth providers, secrets management, external services)

End your response with a concise **runtime_config_locations_and_description** block (≤ 400 words)
summarising where configs live and what downstream agents should look for. This summary
will be passed verbatim to the Architecture and Threat Modeler agents.
"""


async def run_runtime_config_stage(
    project_id: int,
    project_dir: str,
    cloned_repos: List[Dict[str, Any]],
    runtime_configs: List[Dict[str, Any]],
    org_id: Optional[int] = None,
    fast_mode: bool = True,
    manifest: Optional[Dict[str, Any]] = None,
) -> str:
    """Run Stage 1: Runtime Configuration. Returns the agent's result_text.

    When ``manifest`` is provided, checks the file-system cache first (keyed by
    manifest content hash). Cache TTL = 7 days (RUNTIME_CONFIG_CACHE_TTL_SECONDS).
    """
    from ai_runtime import agent_runtime
    from ai_runtime.schemas import AgentRequest, LLMCallMetadata
    from project_analysis.helpers.create_agents import create_project_analysis_agents
    from project_analysis.stages.runtime_config import RuntimeConfigCache

    # Stage-1 cache: skip LLM if manifest hasn't changed since last run
    if manifest:
        cache = RuntimeConfigCache(project_id, org_id=org_id)
        cached = cache.get(manifest)
        if cached:
            logger.info(
                "Stage 1 (Runtime Config) CACHE HIT: project_id=%s returning cached result (%d chars)",
                project_id,
                len(cached),
            )
            return cached

    timeout = _stage_timeout("runtime_config", fast_mode)
    specs = create_project_analysis_agents()
    spec = specs["runtime-configuration"]
    deadline = time.monotonic() + timeout

    request = AgentRequest(
        agent_key="runtime-configuration",
        system_prompt=spec.prompt,
        user_prompt=_build_runtime_config_user_message(
            project_id, project_dir, cloned_repos, runtime_configs, org_id=org_id
        ),
        model_alias=spec.model_alias,
        tools=spec.tools,
        cwd=project_dir,
        metadata=LLMCallMetadata(
            project_id=str(project_id),
            feature_name="project_analysis",
            agent_key="runtime-configuration",
            pipeline_stage="runtime_config",
            purpose="Discover and inventory runtime configuration across all repos",
        ),
        stage_deadline_monotonic=deadline,
    )

    logger.info("Stage 1 (Runtime Config) starting: project_id=%s timeout=%.0fs", project_id, timeout)
    result_text = ""
    _set_vfs_stage_deadline(project_id, deadline)
    try:
        response = await asyncio.wait_for(agent_runtime.run(request), timeout=timeout)
        logger.info(
            "Stage 1 (Runtime Config) completed: project_id=%s tokens=%s latency_ms=%s",
            project_id,
            response.total_tokens,
            response.latency_ms,
        )
        result_text = response.result_text or ""
    except asyncio.TimeoutError:
        logger.warning(
            "Stage 1 (Runtime Config) timed out after %.0fs for project_id=%s — continuing with empty summary",
            timeout,
            project_id,
        )
    except asyncio.CancelledError:
        logger.warning(
            "Stage 1 (Runtime Config) cancelled for project_id=%s — continuing with empty summary",
            project_id,
        )
    except Exception as exc:
        logger.exception("Stage 1 (Runtime Config) failed for project_id=%s: %s", project_id, exc)
    finally:
        _set_vfs_stage_deadline(project_id, None)

    # Store in cache if we got a result and manifest was provided
    if manifest and result_text:
        try:
            cache = RuntimeConfigCache(project_id, org_id=org_id)
            cache.put(manifest, result_text)
        except Exception as cache_exc:
            logger.debug("Stage 1 cache write failed (non-fatal): %s", cache_exc)

    return result_text


# ---------------------------------------------------------------------------
# Stage 2: Architecture
# ---------------------------------------------------------------------------


def _build_architecture_user_message(
    project_id: int,
    project_dir: str,
    cloned_repos: List[Dict[str, Any]],
    runtime_summary: str,
    initial_edges: Optional[List[Dict[str, Any]]] = None,
    org_id: Optional[int] = None,
) -> str:
    from project_analysis.workspace import analysis_root, inputs_root

    analysis_dir = str(analysis_root(project_id, org_id=org_id))
    repo_connections_path = str(inputs_root(project_id, org_id=org_id) / "repo_connections.json")

    edges_block = ""
    if initial_edges:
        edges_lines = "\n".join(
            f"  - {e.get('from', '')} -> {e.get('to', '')} ({e.get('edge_type', 'connection')})" for e in initial_edges
        )
        edges_block = f"\n## Known inter-repo edges (from user canvas)\n{edges_lines}\n"

    runtime_block = (
        f"\n## Runtime config summary (from Stage 1)\n{runtime_summary}\n"
        if runtime_summary.strip()
        else "\n## Runtime config summary\n(not available — Stage 1 timed out)\n"
    )

    return f"""Build the security-oriented architecture diagram for project_id={project_id}.

## Repositories (access via VFS tools — repos are NOT cloned to disk)
{_repo_lines(cloned_repos)}

## Repo connectivity file
{repo_connections_path}
(Read this local workspace file to understand inter-repo connections defined by the user.)
{edges_block}{runtime_block}
## Source code access (zero-clone VFS)
Repos are NOT on disk. Use these VFS tools to read source files:
- **vfs_list_repos**(project_id={project_id}) — list available repos
- **vfs_get_repo_info**(project_id={project_id}, repo="owner/repo") — get repo metadata
- **vfs_glob**(project_id={project_id}, repo="owner/repo", pattern="**/*.py") — find files
- **vfs_list_directory**(project_id={project_id}, repo="owner/repo", path="") — browse root directory ONCE only
- **vfs_read_file**(project_id={project_id}, repo="owner/repo", path="src/main.py") — read a file
- **vfs_read_files_batch**(project_id={project_id}, repo="owner/repo", paths=["f1","f2"]) — read multiple files at once

Use Read/Glob/Grep only for workspace-local files (analysis/, inputs/, runtime_configs/).
Use list_project_workspace to inspect the local workspace directory structure.

## CRITICAL: Efficient exploration strategy (follow this exactly)
1. Call vfs_list_repos once to confirm available repos.
2. Call vfs_list_directory(path="") ONCE per repo to see the root structure.
3. Immediately read key architecture files using vfs_read_files_batch — do NOT recursively explore subdirectories:
   - Always read: README.md, docker-compose.yml, docker-compose.yaml, package.json, requirements.txt, pyproject.toml, Makefile
   - If monorepo: read packages/*/package.json, services/*/package.json, apps/*/package.json in ONE batch call
   - If Python: read setup.py, pyproject.toml, main.py, app.py, wsgi.py, asgi.py
4. Read 2-3 service entry points (e.g. src/index.js, main.py, app.py) to identify components.
5. Do NOT call vfs_list_directory more than 3 times total. Do NOT explore every subdirectory.
6. After reading files, IMMEDIATELY build and save the architecture diagram. Do not delay saving.

## Analysis directory (save artifacts here)
{analysis_dir}

## Your task
Produce a **detailed, security-oriented** Mermaid architecture diagram that captures:
- All major components and services per repo
- Trust boundaries (as subgraphs)
- Data flows between components
- Communication paths (APIs, queues, databases, external services)
- Authentication and authorization points
- Entry/exit points and network boundaries
- Sensitive data flows

Follow the exploration strategy above (max 3 vfs_list_directory calls total), then build and save the diagram immediately.

After completing the diagram:
1. Save it with mcp__patools__save_analysis_artifact(project_id={project_id}, filename="architecture.mmd", content=<diagram>)
2. Validate with mcp__patools__validate_mermaid_diagram(project_id={project_id}, filename="architecture.mmd") — fix any errors until it passes
3. List outputs with mcp__patools__list_analysis_outputs(project_id={project_id}) — checks only Stage 2 artifacts (architecture.mmd); later-stage files are not required yet.
"""


async def run_architecture_stage(
    project_id: int,
    project_dir: str,
    cloned_repos: List[Dict[str, Any]],
    runtime_summary: str,
    initial_edges: Optional[List[Dict[str, Any]]] = None,
    org_id: Optional[int] = None,
    fast_mode: bool = True,
    manifest: Optional[Dict[str, Any]] = None,
) -> str:
    """Run Stage 2: Architecture. Returns the architecture.mmd content (always non-empty).

    When ARCHITECTURE_STAGE_MODE=skeleton_enrich, uses the Python skeleton builder
    + bounded single LLM call instead of the free-exploration agent loop (legacy mode).
    """
    from project_analysis.stages.architecture_skeleton import (
        SKELETON_ENRICH_ENABLED,
        build_architecture_skeleton,
        enrich_skeleton_with_llm,
    )

    if SKELETON_ENRICH_ENABLED and manifest:
        logger.info("Stage 2 (Architecture) SKELETON_ENRICH mode: project_id=%s", project_id)
        from project_analysis.workspace import analysis_root

        try:
            skeleton = await build_architecture_skeleton(
                project_id,
                manifest,
                cloned_repos,
                service_connections=initial_edges,
            )
            mmd = await enrich_skeleton_with_llm(skeleton, runtime_summary=runtime_summary, project_id=project_id)
            if mmd:
                # Save to disk for downstream consumers
                aroot = analysis_root(project_id, org_id=org_id)
                aroot.mkdir(parents=True, exist_ok=True)
                (aroot / "architecture.mmd").write_text(mmd, encoding="utf-8")
                logger.info(
                    "Stage 2 (Architecture) skeleton_enrich complete: project_id=%s mmd_len=%d",
                    project_id,
                    len(mmd),
                )
                return mmd
        except Exception as exc:
            logger.warning("Stage 2 (Architecture) skeleton_enrich failed, falling back to legacy: %s", exc)
        # Fall through to legacy mode on any error
    from ai_runtime import agent_runtime
    from ai_runtime.config import get_alias_config
    from ai_runtime.schemas import AgentRequest, LLMCallMetadata
    from project_analysis.architecture_artifacts import finalize_architecture_mmd
    from project_analysis.architecture_budget import load_architecture_budget
    from project_analysis.helpers.create_agents import create_project_analysis_agents
    from project_analysis.workspace import analysis_root

    budget = load_architecture_budget(fast_mode)
    specs = create_project_analysis_agents()
    spec = specs["architecture"]

    # Resolve alias timeout for observability (do not use to override; budget is the source)
    try:
        alias_cfg = get_alias_config(spec.model_alias)
        alias_timeout = alias_cfg.timeout_seconds
    except Exception:
        alias_timeout = None

    logger.info(
        "Stage 2 (Architecture) starting: project_id=%s budget=%s alias_timeout=%s",
        project_id,
        budget,
        alias_timeout,
    )

    deadline = time.monotonic() + budget.total_seconds
    request = AgentRequest(
        agent_key="architecture",
        system_prompt=spec.prompt,
        user_prompt=_build_architecture_user_message(
            project_id,
            project_dir,
            cloned_repos,
            runtime_summary,
            initial_edges=initial_edges,
            org_id=org_id,
        ),
        model_alias=spec.model_alias,
        tools=spec.tools,
        cwd=project_dir,
        metadata=LLMCallMetadata(
            project_id=str(project_id),
            feature_name="project_analysis",
            agent_key="architecture",
            pipeline_stage="architecture",
            purpose="Build security-oriented architecture diagram",
        ),
        max_iterations=budget.max_steps,
        stage_deadline_monotonic=deadline,
        idle_timeout_seconds=budget.idle_timeout_seconds,
    )

    from project_analysis.tools import set_list_outputs_pipeline_stage

    outcome = "success"
    agent_text = ""
    set_list_outputs_pipeline_stage("architecture")
    _set_vfs_stage_deadline(project_id, deadline)
    try:
        response = await asyncio.wait_for(agent_runtime.run(request), timeout=budget.total_seconds)
        agent_text = response.result_text or ""
        logger.info(
            "Stage 2 (Architecture) completed: project_id=%s tokens=%s latency_ms=%s outcome=%s",
            project_id,
            response.total_tokens,
            response.latency_ms,
            outcome,
        )
    except asyncio.TimeoutError:
        outcome = "timeout"
        logger.warning(
            "Stage 2 (Architecture) timed out after %.0fs for project_id=%s — recovering artifact",
            budget.total_seconds,
            project_id,
        )
    except asyncio.CancelledError:
        outcome = "cancelled"
        logger.warning(
            "Stage 2 (Architecture) cancelled for project_id=%s — recovering artifact",
            project_id,
        )
        raise
    except Exception as exc:
        outcome = "error"
        logger.exception("Stage 2 (Architecture) failed for project_id=%s: %s", project_id, exc)
    finally:
        set_list_outputs_pipeline_stage(None)
        _set_vfs_stage_deadline(project_id, None)
        content, source, fallback_used = finalize_architecture_mmd(
            project_id,
            org_id=org_id,
            agent_text=agent_text,
            cloned_repos=cloned_repos,
            initial_edges=initial_edges,
        )
        artifact_path = str(analysis_root(project_id, org_id=org_id) / "architecture.mmd")
        logger.info(
            "Stage 2 (Architecture) artifact finalized: project_id=%s outcome=%s source=%s fallback=%s len=%s path=%s",
            project_id,
            outcome,
            source,
            fallback_used,
            len(content),
            artifact_path,
        )
        if fallback_used:
            try:
                from project_analysis.meta_orchestrator_agent import _increment_fallback_counter

                _increment_fallback_counter(stage="2")
            except Exception:
                pass

    return content


# ---------------------------------------------------------------------------
# Stage 3: Threat Modeler
# ---------------------------------------------------------------------------


def _build_threat_modeler_user_message(
    project_id: int,
    project_dir: str,
    cloned_repos: List[Dict[str, Any]],
    arch_mmd: str,
    runtime_summary: str,
    manifest: Dict[str, Any],
    org_id: Optional[int] = None,
) -> str:
    from project_analysis.manifest_builder import manifest_to_prompt_text
    from project_analysis.workspace import analysis_root

    analysis_dir = str(analysis_root(project_id, org_id=org_id))
    manifest_text = manifest_to_prompt_text(manifest, max_chars=40_000)

    # Production: all 7 specialists. Parity mode reverts to 5 for old-SDK benchmarking.
    if _is_parity_mode():
        _specialist_list = "UntrustedInputFlow, AuthorizationInvariant, RuntimeExposure, StateMachine, AISurface"
        _specialist_count = "five"
    else:
        _specialist_list = (
            "UntrustedInputFlow, AuthorizationInvariant, IntegrityBoundary, RuntimeExposure, "
            "StateMachine, DangerousCapability, AISurface"
        )
        _specialist_count = "seven"

    if _is_phase3_enabled():
        _phase3_instruction = (
            "Phase 3 (coverage gap analysis) is REQUIRED — do not skip it. "
            "Any file in the manifest that was not examined by any sub-agent must be targeted by a supplementary pass."
        )
    else:
        _phase3_instruction = (
            "Phase 3 (coverage gap analysis) is OPTIONAL — skip it unless significant gaps are obvious "
            "from sub-agent outputs. Proceed directly to aggregation after specialist runs complete."
        )

    mode_instruction = (
        "A pre-built codebase manifest is provided below. "
        "Skip Phase 1 (file enumeration) — the manifest replaces it. "
        f"Go directly to Phase 2 (launch all {_specialist_count} threat sub-agents simultaneously in parallel). "
        + _phase3_instruction
    )

    arch_block = (
        f"\n## Architecture diagram\n```\n{arch_mmd[:15000]}\n```\n"
        if arch_mmd
        else "\n## Architecture diagram\n(not available — Architecture stage timed out)\n"
    )

    runtime_block = (
        f"\n## Runtime config summary\n{runtime_summary}\n"
        if runtime_summary.strip()
        else "\n## Runtime config summary\n(not available)\n"
    )

    return f"""{mode_instruction}

## Repositories (access via VFS tools — repos are NOT cloned to disk)
{_repo_lines(cloned_repos)}
{arch_block}{runtime_block}
## Source code access (zero-clone VFS)
Repos are NOT on disk. Sub-agents must use VFS tools to read source code:
- **vfs_list_repos**(project_id={project_id}) — list available repos
- **vfs_glob**(project_id={project_id}, repo="owner/repo", pattern="**/*.py") — find files
- **vfs_read_file**(project_id={project_id}, repo="owner/repo", path="src/auth.py") — read a file
- **vfs_read_files_batch**(project_id={project_id}, repo="owner/repo", paths=["f1","f2"]) — read multiple
- **vfs_grep**(project_id={project_id}, repo="owner/repo", pattern="def ", file_glob="**/*.py") — search

Pass project_id={project_id} to each sub-agent in the task context so they can use VFS tools.

## Pre-built codebase manifest (use this instead of running Phase 1 enumeration)
{manifest_text}

## Analysis directory (save artifacts here)
{analysis_dir}

## Your task
Begin threat modeling — Phase 1 manifest is already provided above.

Launch the {_specialist_count} sub-agents simultaneously in parallel:
{_specialist_list}.

**Important:** In your first delegation turn, issue {_specialist_count} Task tool calls in **one** assistant message (one Task per sub-agent) so they run concurrently. Do not launch specialists one at a time across multiple turns.

Provide each sub-agent with: the architecture diagram, runtime config summary,
the relevant sections of the pre-built manifest, and project_id={project_id} for VFS access.

After sub-agents complete:
- {_phase3_instruction}
- Aggregate and deduplicate all findings.
- Save with mcp__patools__save_analysis_artifact(project_id={project_id}, filename="threat_model.json", content=<json>)
- Confirm with mcp__patools__list_analysis_outputs(project_id={project_id}) — checks architecture.mmd and threat_model.json only (validated file is Stage 4).


## threat_model.json required schema (STRICT — use exactly this top-level structure)
The content you pass to mcp__patools__save_analysis_artifact MUST be a JSON object with
these two top-level keys:
  {{
    "metadata": {{
      "generated_at": "<ISO-8601 UTC timestamp>",
      "repositories": [],
      "total_findings": <integer count of findings array>
    }},
    "findings": [ ... ]
  }}

Each element of "findings" MUST conform to the canonical finding schema below.
Do NOT use "aggregated_findings" as the top-level key — the pipeline reads "findings".
When aggregating sub-agent threat_candidate.v1 output (which uses flat file_path/line/description
fields), convert to the canonical format: map file_path+line → locations[0], description →
threat_description, recommendation → fix, and populate impact, attack, exploit, confidence,
archetype.

{THREAT_MODEL_FINDING_SCHEMA_PROMPT}
"""


async def run_threat_modeler_stage(
    project_id: int,
    project_dir: str,
    cloned_repos: List[Dict[str, Any]],
    arch_mmd: str,
    runtime_summary: str,
    manifest: Dict[str, Any],
    fast_mode: bool = True,
    org_id: Optional[int] = None,
) -> None:
    """Run Stage 3: Threat Modeler. Agent saves threat_model.json to disk."""
    from ai_runtime import agent_runtime
    from ai_runtime.schemas import AgentRequest, LLMCallMetadata
    from project_analysis.helpers.create_agents import create_project_analysis_agents

    timeout = _stage_timeout("threat_modeler", fast_mode)
    specs = create_project_analysis_agents()
    spec = specs["threat_modeler"]

    # Build sub-agent specs for Task delegation from the agent registry.
    # create_project_analysis_agents() already applies parity filtering, so any
    # specialist present in specs is available for the threat modeler to delegate to.
    _sub_agent_keys = {
        "untrusted_input_flow",
        "authorization_invariant",
        "integrity_boundary",
        "runtime_exposure",
        "state_machine",
        "dangerous_capability",
        "ai_surface",
    }
    sub_agent_specs = {k: v for k, v in specs.items() if k in _sub_agent_keys}

    logger.info(
        "Stage 3 threat specialist model map: %s",
        {k: v.model_alias for k, v in sorted(sub_agent_specs.items())},
    )

    deadline = time.monotonic() + timeout
    request = AgentRequest(
        agent_key="threat_modeler",
        system_prompt=spec.prompt,
        user_prompt=_build_threat_modeler_user_message(
            project_id,
            project_dir,
            cloned_repos,
            arch_mmd,
            runtime_summary,
            manifest,
            org_id=org_id,
        ),
        model_alias=spec.model_alias,
        tools=spec.tools,
        sub_agent_specs=sub_agent_specs,
        cwd=project_dir,
        metadata=LLMCallMetadata(
            project_id=str(project_id),
            feature_name="project_analysis",
            agent_key="threat_modeler",
            pipeline_stage="threat_modeler",
            purpose="Threat modeling with coverage gap analysis (Phase 3)",
        ),
        stage_deadline_monotonic=deadline,
    )

    from project_analysis.tools import set_list_outputs_pipeline_stage

    logger.info(
        "Stage 3 (Threat Modeler) starting: project_id=%s timeout=%.0fs fast_mode=%s sub_agents=%s",
        project_id,
        timeout,
        fast_mode,
        list((request.sub_agent_specs or {}).keys()),
    )
    set_list_outputs_pipeline_stage("threat_modeler")
    _set_vfs_stage_deadline(project_id, deadline)
    response = None
    try:
        response = await asyncio.wait_for(agent_runtime.run(request), timeout=timeout)
        logger.info(
            "Stage 3 (Threat Modeler) completed: project_id=%s tokens=%s latency_ms=%s",
            project_id,
            response.total_tokens,
            response.latency_ms,
        )
    except asyncio.TimeoutError:
        logger.warning(
            "Stage 3 (Threat Modeler) timed out after %.0fs for project_id=%s — reading whatever was saved",
            timeout,
            project_id,
        )
    except asyncio.CancelledError:
        logger.warning(
            "Stage 3 (Threat Modeler) cancelled for project_id=%s — reading whatever was saved",
            project_id,
        )
    except Exception as exc:
        logger.exception("Stage 3 (Threat Modeler) failed for project_id=%s: %s", project_id, exc)
    finally:
        set_list_outputs_pipeline_stage(None)
        _set_vfs_stage_deadline(project_id, None)

    if response and response.sub_results:
        from project_analysis.threat_aggregation import augment_threat_model_from_sub_results
        from project_analysis.workspace import analysis_root

        repo_names = [
            str(r.get("full_name") or r.get("repo") or "") for r in cloned_repos if r.get("full_name") or r.get("repo")
        ]
        threat_path = analysis_root(project_id, org_id=org_id) / "threat_model.json"
        augment_threat_model_from_sub_results(
            threat_path,
            response.sub_results,
            repo_names,
        )


# ---------------------------------------------------------------------------
# Stage 4: Verification Engine
# ---------------------------------------------------------------------------


def _cap_findings_for_verification(
    threat_model: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Return a copy of threat_model with findings capped at MAX_FINDINGS_PRE_VERIFICATION.

    Findings are sorted by severity (descending) before the cap so the highest-risk
    items are always included. The original dict is not mutated.
    """
    from project_analysis.constants import MAX_FINDINGS_PRE_VERIFICATION, SEVERITY_SCORE_MAP

    if threat_model is None:
        return None
    findings = list(threat_model.get("findings", []))
    if len(findings) <= MAX_FINDINGS_PRE_VERIFICATION:
        return threat_model

    findings.sort(
        key=lambda f: (
            -SEVERITY_SCORE_MAP.get(str(f.get("severity") or f.get("severity_raw") or "info").lower(), 1),
            str(f.get("category") or ""),
            str(f.get("file_path") or ""),
        )
    )
    capped = findings[:MAX_FINDINGS_PRE_VERIFICATION]
    result = dict(threat_model)
    result["findings"] = capped
    if isinstance(result.get("metadata"), dict):
        result["metadata"] = {**result["metadata"], "total_findings": len(capped)}
    logger.info(
        "Capped findings for verification: %d → %d (kept top by severity)",
        len(findings),
        MAX_FINDINGS_PRE_VERIFICATION,
    )
    return result


def _build_verification_user_message(
    project_id: int,
    project_dir: str,
    threat_model: Optional[Dict[str, Any]],
    arch_mmd: str,
    org_id: Optional[int] = None,
) -> str:
    from project_analysis.constants import MAX_FINDINGS_PRE_VERIFICATION
    from project_analysis.workspace import analysis_root

    analysis_dir = str(analysis_root(project_id, org_id=org_id))

    if threat_model:
        findings_count = len(threat_model.get("findings", []))
        # When cap is effectively unlimited (parity mode), show all findings up to a
        # generous char limit so the prompt doesn't exceed context window.
        _cap = MAX_FINDINGS_PRE_VERIFICATION
        _is_capped = findings_count > _cap
        prompt_char_limit = max(_cap * 1500, 120_000)
        threat_model_json = json.dumps(threat_model, indent=2)[:prompt_char_limit]
        if _is_capped:
            threat_block = (
                f"\n## Threat model to verify ({findings_count} findings — pre-capped to {_cap} max by severity)\n"
                f"```json\n{threat_model_json}\n```\n"
            )
        else:
            threat_block = (
                f"\n## Threat model to verify ({findings_count} findings)\n```json\n{threat_model_json}\n```\n"
            )
    else:
        threat_block = "\n## Threat model\n(threat_model.json not found — Stage 3 may have failed)\n"

    arch_block = (
        f"\n## Architecture diagram\n```\n{arch_mmd[:4000]}\n```\n"
        if arch_mmd
        else "\n## Architecture diagram\n(not available)\n"
    )

    _findings_count_display = len(threat_model.get("findings", [])) if threat_model else 0
    _task_preamble = (
        f"You have {_findings_count_display} findings to verify. "
        "Verify each finding with deep, evidence-backed analysis — do NOT skim."
        if _findings_count_display > 0
        else "No threat model findings were provided (Stage 3 may have failed)."
    )

    return f"""Verify and deduplicate the threat model for project_id={project_id}.
{threat_block}{arch_block}
## Source code access (zero-clone VFS)
Repos are NOT on disk. Use VFS tools to verify code evidence:
- **vfs_read_file**(project_id={project_id}, repo="owner/repo", path="src/auth.py") — read cited file
- **vfs_read_files_batch**(project_id={project_id}, repo="owner/repo", paths=["f1","f2"]) — read multiple
- **vfs_grep**(project_id={project_id}, repo="owner/repo", pattern="pattern", file_glob="**/*.py")
- **vfs_list_repos**(project_id={project_id}) — list repos if repo name is unclear

For evidence checks, prefer **one** vfs_read_files_batch call with all cited paths instead of
many separate vfs_read_file calls (avoids tool loops). The file_path in findings includes the
repo prefix (e.g. "jash-CT/M1/src/auth.py") — use repo="jash-CT/M1" and path="src/auth.py".

Use Read/Glob/Grep only for workspace-local files (analysis/, inputs/).

## Analysis directory (save artifacts here)
{analysis_dir}

## Your task
{_task_preamble}

For each finding you MUST:
1. Read cited files via vfs_read_files_batch (all paths in one call when possible), or vfs_read_file once per unique file.
2. Verify the evidence snippet exists verbatim (or near-verbatim) in the file.
3. Confirm the exploit path is realistic given the architecture diagram.
4. Assess severity appropriateness; override if miscalibrated.
5. Detect and merge any remaining semantic duplicates.

You may use list_project_workspace for safe workspace-local path inspection.

After verification:
1. Save with mcp__patools__save_analysis_artifact(project_id={project_id}, filename="validated_deduplicated_threat_model.json", content=<json>)
2. Confirm with mcp__patools__list_analysis_outputs(project_id={project_id}) — checks all three pipeline artifacts including validated_deduplicated_threat_model.json.

Do not add new findings; only validate, reject, or override existing ones.
"""


async def run_verification_stage(
    project_id: int,
    project_dir: str,
    threat_model: Optional[Dict[str, Any]],
    arch_mmd: str,
    org_id: Optional[int] = None,
    fast_mode: bool = True,
) -> None:
    """Run Stage 4: Verification Engine. Agent saves validated_deduplicated_threat_model.json."""
    from ai_runtime import agent_runtime
    from ai_runtime.schemas import AgentRequest, LLMCallMetadata
    from project_analysis.helpers.create_agents import create_project_analysis_agents

    timeout = _stage_timeout("verification", fast_mode)
    specs = create_project_analysis_agents()
    spec = specs["verification-engine"]

    # Cap findings before passing to the verifier so it can read deep evidence on all of them.
    capped_threat_model = _cap_findings_for_verification(threat_model)

    deadline = time.monotonic() + timeout
    request = AgentRequest(
        agent_key="verification-engine",
        system_prompt=spec.prompt,
        user_prompt=_build_verification_user_message(
            project_id,
            project_dir,
            capped_threat_model,
            arch_mmd,
            org_id=org_id,
        ),
        model_alias=spec.model_alias,
        tools=spec.tools,
        cwd=project_dir,
        metadata=LLMCallMetadata(
            project_id=str(project_id),
            feature_name="project_analysis",
            agent_key="verification-engine",
            pipeline_stage="verification",
            purpose="Verify and deduplicate threat model findings",
        ),
        stage_deadline_monotonic=deadline,
    )

    from project_analysis.tools import set_list_outputs_pipeline_stage

    logger.info("Stage 4 (Verification) starting: project_id=%s timeout=%.0fs", project_id, timeout)
    set_list_outputs_pipeline_stage("verification")
    _set_vfs_stage_deadline(project_id, deadline)
    try:
        response = await asyncio.wait_for(agent_runtime.run(request), timeout=timeout)
        logger.info(
            "Stage 4 (Verification) completed: project_id=%s tokens=%s latency_ms=%s",
            project_id,
            response.total_tokens,
            response.latency_ms,
        )
    except asyncio.TimeoutError:
        logger.warning(
            "Stage 4 (Verification) timed out after %.0fs for project_id=%s",
            timeout,
            project_id,
        )
    except asyncio.CancelledError:
        logger.warning(
            "Stage 4 (Verification) cancelled for project_id=%s",
            project_id,
        )
    except Exception as exc:
        logger.exception("Stage 4 (Verification) failed for project_id=%s: %s", project_id, exc)
    finally:
        set_list_outputs_pipeline_stage(None)
        _set_vfs_stage_deadline(project_id, None)
