"""
Meta orchestrator for Project Analysis: staged execution (meta → architecture → threat
supervisor → sub-agents → verifier), schema-first validation, and deterministic postprocess.

Storage: Analysis output is persisted by the Celery task via ProjectAnalysisService
.save_stage_artifacts() into ProjectAnalysisResult (DB). Agent conversation memory
and raw message dumps are not saved; only the final structured artifacts are.
Logging: logger is used here; when the task runs in a Celery worker, these logs
appear in the worker process stdout/logs (e.g. celery-worker logs).
"""

from dotenv import load_dotenv

load_dotenv()

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from project_analysis.canonical_schemas import (
    SCHEMA_VERSION_ARCHITECTURE,
    THREAT_MODEL_FINDING_SCHEMA_PROMPT,
)
from project_analysis.constants import (
    ANALYSIS_FOLDER_ALLOWED_DIRS,
    FILE_PATH_INSTRUCTION,
    WORKSPACE_WRITE_INSTRUCTION,
    analysis_folder_allowed_filenames,
)
from project_analysis.deterministic_postprocess import (
    apply_deterministic_postprocess,
    canonical_finding_id,
    normalize_file_path,
    normalize_severity_label,
    severity_score,
)
from project_analysis.schema_validator import (
    validate_schema_or_raise,
)
from project_analysis.workspace import (
    analysis_root,
    inputs_root,
    project_root,
    repos_root,
    runtime_config_root,
    scanner_findings_root,
    unified_findings_path,
)

logger = logging.getLogger(__name__)


def _build_autofix_summary_from_report(autofix_results: Dict[str, Any]) -> Dict[str, Any]:
    """Aggregate tier counts and PR URLs for persisted analysis result."""
    items = autofix_results.get("autofix_results") or []
    tier_distribution = {"TIER_1": 0, "TIER_2": 0, "TIER_3": 0}
    applied_fixes = 0
    pr_urls: list[str] = []
    for item in items:
        tier = str(item.get("tier") or "").upper()
        if tier in tier_distribution:
            tier_distribution[tier] += 1
        patch = str(item.get("patch") or "").strip()
        if patch:
            applied_fixes += 1
        meta = item.get("metadata") or {}
        url = meta.get("pr_url")
        if isinstance(url, str) and url.strip():
            pr_urls.append(url.strip())
    return {
        "total_findings": int(autofix_results.get("total_findings") or len(items)),
        "tier_distribution": tier_distribution,
        "applied_fixes": applied_fixes,
        "pull_requests_opened": len(pr_urls),
        "pull_request_urls": pr_urls,
    }


# When True, allow minimal artifacts when SDK fails or returns no report (debug only).
# When False (default), agent execution failures surface as job failures.
USE_FALLBACK_ARTIFACTS = os.getenv("PROJECT_ANALYSIS_USE_FALLBACK", "0").strip().lower() in ("1", "true", "yes")


# -----------------------------------------------------------------------------
# Starting prompt for SDK-driven runs: what project, what to do, and agent roles.
# -----------------------------------------------------------------------------


def build_starting_prompt(
    project_id: int,
    project_dir: str,
    cloned_repos: List[Dict[str, Any]],
    runtime_configs: List[Dict[str, Any]],
    initial_edges: Optional[List[Dict[str, Any]]] = None,
    org_id: Optional[int] = None,
) -> str:
    """Build the full starting prompt so the SDK run knows context and required output format."""
    repo_lines = "\n".join(
        f"  - {r.get('full_name', '')} (path: {r.get('codebase_path', '')})" for r in (cloned_repos or [])
    )
    config_summary = "None"
    if runtime_configs:
        config_summary = ", ".join(str(c.get("config_name", c.get("id", ""))) for c in runtime_configs)

    edges_block = ""
    if initial_edges:
        edges_lines = "\n".join(
            f"  - {e.get('from', '')} -> {e.get('to', '')} ({e.get('edge_type', 'connection')})" for e in initial_edges
        )
        edges_block = f"\n- **Known edges** (use as hints for cross-repo connectivity):\n{edges_lines}\n"

    analysis_dir = str(analysis_root(project_id, org_id=org_id))
    inputs_dir = str(inputs_root(project_id, org_id=org_id))
    workspace_dir = str(project_root(project_id, org_id=org_id))
    repos_dir = str(repos_root(project_id, org_id=org_id))
    runtime_dir = str(runtime_config_root(project_id, org_id=org_id))
    repo_connections_path = str(inputs_root(project_id, org_id=org_id) / "repo_connections.json")
    return f"""You are running a **project analysis** for the following project. Your working directory (cwd) is confined to the configured project analysis scope: {project_dir}. Do not read or write outside this project workspace tree.

## Project under analysis
- **project_id**: {project_id}
- **Project workspace root**: {workspace_dir}
- **Repos directory**: {repos_dir}
- **Runtime configs directory**: {runtime_dir}
- **Inputs directory**: {inputs_dir}
- **Repo connectivity file**: {repo_connections_path}
- **Analysis directory**: {analysis_dir}
- **Repos** (fetched on-demand via VFS — no local clone exists):
{repo_lines or "  (none)"}
- **Runtime configs** (already uploaded): {config_summary}
{edges_block}

## Workspace file creation rule
{WORKSPACE_WRITE_INSTRUCTION}

## High-level goal
Coordinate the project analysis workflow without doing the downstream agents' jobs yourself. The pipeline must: (1) run Runtime Configuration agent first and capture where configs are and a short description for downstream agents, (2) run Architecture agent to build a detailed security-oriented diagram using repo_connections and runtime config summary, (3) run Threat Modeler with the architecture diagram, runtime config summary, and frontend repo connectivity as its map and require it to launch all seven threat sub-agents simultaneously in parallel, and (4) run Verification Engine to validate findings. The architecture and threat-model outputs are generated, saved, validated, and listed by the downstream stage agents that own them; you coordinate and pass them through. Do not create or invoke any agent other than the agents explicitly named below.

## Repo connections (for Architecture agent)
In the **project inputs folder** ({inputs_dir}) a file **repo_connections.json** is written before agents run. It contains user-defined connections from the frontend React Flow canvas: repos (full_name, ref) and connections (from, to, edge_type, label). The Architecture agent and the Threat Modeler must use this frontend repo connectivity directly as authoritative inter-repo context. Do not assume this file is reachable only via a single relative path; use the explicit path above.

## Source code access (zero-clone VFS)
**Repos are NOT cloned to disk.** Source code is fetched on-demand via VCS API using these MCP tools.
**All VFS tools require `project_id={project_id}` as the first argument.**
- **vfs_list_repos**(project_id={project_id}) — list all repos in this analysis session
- **vfs_get_repo_info**(project_id={project_id}, repo="owner/repo") — get metadata for a repo
- **vfs_glob**(project_id={project_id}, repo="owner/repo", pattern="**/*.py") — list files matching a glob pattern
- **vfs_list_directory**(project_id={project_id}, repo="owner/repo", path="src/") — list a directory
- **vfs_read_file**(project_id={project_id}, repo="owner/repo", path="src/main.py") — read a single file
- **vfs_read_files_batch**(project_id={project_id}, repo="owner/repo", paths_csv="file1.py,file2.py") — read multiple files at once (preferred for performance)
- **vfs_grep**(project_id={project_id}, repo="owner/repo", pattern="def ", file_glob="**/*.py") — search for a pattern

Use these VFS tools to read ALL source code. Do NOT use Read/Glob/Grep on repo paths — those tools are only for workspace-local files (analysis/, inputs/, runtime_configs/).

## Workspace listing tool
Worker agents may use **list_project_workspace**(project_id={project_id}, path=<relative_or_absolute_path>) to list files or directories only inside the project workspace root `{workspace_dir}`. The tool is OS-agnostic and returns a structured listing that is easy for an LLM to parse. If a requested path resolves outside the project workspace, the tool returns an access-blocked response and must be treated as not accessible. Use it when you need a safe directory listing of runtime_configs, inputs, analysis, or subdirectories within them.

## File paths in outputs (all agents)
{FILE_PATH_INSTRUCTION}

## Agent roles (strict order: Runtime Config → Architecture → Threat Modeler → Verification)
1. **Meta Orchestrator (you)** – Run first and organize the pipeline. Delegate in this exact order; do not do their work yourself. You do not author the architecture or threat-model content yourself. After Runtime Configuration agent returns, synthesize a short **runtime_config_locations_and_description** (where configs were found, what to look for) and pass it to the Architecture and Threat Modeler agents. Do not create, invoke, or suggest any agent other than Runtime Configuration agent, Architecture agent, Threat Modeler, Verification Engine, and the seven named threat sub-agents. You must **not** call **list_project_workspace** yourself; like the artifact tools, it is for worker agents, not the Meta Orchestrator.
2. **Runtime Configuration agent** – Run first among workers. Discovers runtime config in (a) the project runtime_configs directory, (b) inside each repo using **vfs_glob**(project_id={project_id}, repo=...) and **vfs_read_file**(project_id={project_id}, repo=...) VFS tools. Use **list_project_workspace** only for workspace-local inspection. Produces a config inventory and **runtime_config_locations** plus **short_description_for_downstream**. You must capture that and pass it to Architecture and Threat Modeler as runtime_config_locations_and_description.
3. **Architecture agent** – Run after Runtime Configuration. Pass it: the repo list (use **vfs_list_repos**(project_id={project_id}) to enumerate), **repo_connections** / frontend connectivity, and **runtime_config_locations_and_description**. Use **vfs_glob**, **vfs_read_file**, **vfs_read_files_batch**, **vfs_list_directory** — always with project_id={project_id} and repo="owner/repo" — to read source code. Use **list_project_workspace** only for workspace-local inspection. It produces a **detailed, security-oriented** architecture diagram: all major components and services per repo, trust boundaries, data flows, communication paths (APIs, queues, DBs, external services), authentication/authorization points, entry/exit points, sensitive data flows, and network boundaries. This Mermaid diagram is the map for downstream threat modeling. The Architecture agent itself owns `architecture.mmd`: it must save it with **mcp__patools__save_analysis_artifact**, validate it with **mcp__patools__validate_mermaid_diagram**, and then call **mcp__patools__list_analysis_outputs**.
4. **Threat Modeler** – Run after Architecture. Pass it: the architecture Mermaid/artifact, the repo list (use **vfs_list_repos**(project_id={project_id})), **repo_connections** / frontend connectivity, and **runtime_config_locations_and_description**. Use **vfs_glob** and **vfs_read_files_batch** — always with project_id={project_id} and repo="owner/repo" — to enumerate ALL source files across all repos and build a **codebase manifest**, then launch only these seven sub-agents (UntrustedInputFlow, AuthorizationInvariant, IntegrityBoundary, RuntimeExposure, StateMachine, DangerousCapability, AISurface) **simultaneously in parallel** with the manifest as input, then perform a **coverage gap analysis** and launch supplementary passes for any uncovered files, then aggregate and deduplicate findings into the pre-verification threat model. The Threat Modeler itself owns `threat_model.json`: it must save it with **mcp__patools__save_analysis_artifact** only (never Bash or shell) and then call **mcp__patools__list_analysis_outputs**.
5. **Verification Engine** – Run last. Takes the Threat Modeler output; performs sanity checks (evidence, exploitability, path/location correctness, severity overrides). Use **vfs_read_file**(project_id={project_id}, repo=...) to verify code evidence if needed. Produces final verified output. Do not add new findings; only validate, reject, or override. The Verification Engine itself owns `validated_deduplicated_threat_model.json`: it must save it with **mcp__patools__save_analysis_artifact** and then call **mcp__patools__list_analysis_outputs**.

## Saving artifacts to the analysis folder (exactly 3 files)
Exactly **3 files** may be saved to the **analysis folder**: {analysis_dir} using **mcp__patools__save_analysis_artifact** with project_id={project_id}. Artifact ownership is strict: the stage agent that produces an artifact must save it itself. The Meta Orchestrator must not save, read, validate, or list these artifacts itself.

No agent may create scratch files, temp files, JSON dumps, or shell outputs outside `{workspace_dir}` / `cwd`. If a temporary file is needed during analysis, it must be created under the project workspace tree, never in `/tmp` or any other absolute external path.

1. **architecture.mmd** – The **Architecture agent** must save this **immediately after** it completes. The diagram must be a **detailed, security-oriented** Mermaid diagram: per-repo components and services, trust boundaries (subgraphs), data flows, communication paths (APIs, queues, DBs, external services), authentication/authorization points, entry/exit points, and sensitive data flows, not a high-level overview. This file is authored by the Architecture agent and then used as the map for threat modeling. Valid Mermaid: first line exactly `flowchart TD`, subgraph titles in double quotes, node/edge labels in double quotes. The Architecture agent must call **mcp__patools__validate_mermaid_diagram**(project_id={project_id}, filename=architecture.mmd) after saving; fix any syntax errors until validation passes. After that, the Architecture agent must call **mcp__patools__list_analysis_outputs**(project_id={project_id}).

2. **threat_model.json** – The **Threat Modeler** must save its output (aggregated, deduplicated findings from the six parallel sub-agents before verification) with **mcp__patools__save_analysis_artifact** (not Bash), using this exact schema, then call **mcp__patools__list_analysis_outputs**(project_id={project_id}):
{THREAT_MODEL_FINDING_SCHEMA_PROMPT}

3. **validated_deduplicated_threat_model.json** – The **Verification Engine** must save the final verified, de-duplicated threat model **after** it completes with **mcp__patools__save_analysis_artifact**. Use the exact same schema as threat_model.json. After saving, the Verification Engine must call **mcp__patools__list_analysis_outputs**(project_id={project_id}).

Do **not** call **mcp__patools__save_analysis_artifact**, **mcp__patools__read_analysis_artifact**, **mcp__patools__validate_mermaid_diagram**, **mcp__patools__list_analysis_outputs**, or **mcp__patools__list_project_workspace** from the Meta Orchestrator. Those tool calls belong only to the stage agent that owns the artifact or needs workspace-local inspection.

Do **not** save any other files. After all stage agents complete and save their owned artifacts, you may return a brief completion summary of at most 200 words. That summary may mention which stages completed and which artifacts were saved by their owning agents, but must not include full artifact contents.
"""


class ProjectAnalysisAgentError(RuntimeError):
    """Raised when orchestration or schema validation fails."""


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _persist_result_to_analysis_folder(project_id: int, result: Dict[str, Any]) -> None:
    """No-op: only architecture.mmd, threat_model.json, validated_deduplicated_threat_model.json are allowed in analysis folder; those are saved by the agent."""
    pass


def _normalize_system_graph_edges(system_graph: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Ensure edges use schema keys 'from' and 'to'; map from_service/to_service if present."""
    if not system_graph or not isinstance(system_graph, dict):
        return system_graph
    edges = system_graph.get("edges")
    if not isinstance(edges, list):
        return system_graph
    normalized = []
    for e in edges:
        if not isinstance(e, dict):
            normalized.append(e)
            continue
        out = dict(e)
        if "from" not in out and "from_service" in out:
            out["from"] = out.pop("from_service", "")
        if "to" not in out and "to_service" in out:
            out["to"] = out.pop("to_service", "")
        if "confidence" not in out:
            out["confidence"] = 1.0
        if "evidence" not in out:
            out["evidence"] = []
        normalized.append(out)
    system_graph = dict(system_graph)
    system_graph["edges"] = normalized
    return system_graph


def _minimal_system_graph(project_id: int, cloned_repos: List[Dict[str, Any]]) -> Dict[str, Any]:
    repos = []
    for r in cloned_repos or []:
        repo_id = r.get("repository_id") or r.get("org_repository_id") or 0
        repos.append(
            {
                "repo_id": repo_id,
                "full_name": r.get("full_name", ""),
                "path": r.get("codebase_path", ""),
                "provider": r.get("provider", "github"),
                "branch": r.get("branch", ""),
            }
        )
    return {
        "project_id": project_id,
        "generated_at": _utc_iso(),
        "repos": repos,
        "services": [],
        "edges": [],
        "external_dependencies": [],
        "datastores": [],
        "entrypoints": [],
        "runtime_influences": [],
    }


def _minimal_architecture(project_id: int) -> Dict[str, Any]:
    return {
        "project_id": project_id,
        "diagram_nodes": [],
        "diagram_edges": [],
        "trust_boundaries": [],
        "data_flows": [],
        "assumptions": [],
        "open_questions": [],
    }


def _minimal_supervisor_aggregate(project_id: int) -> Dict[str, Any]:
    return {
        "project_id": project_id,
        "sub_agent_runs": [],
        "aggregated_findings": [],
        "coverage_report": {},
        "dropped_duplicates": [],
        "caps_applied": [],
    }


def _minimal_verified_threat_model(project_id: int) -> Dict[str, Any]:
    return {
        "project_id": project_id,
        "verified_findings": [],
        "risk_summary": {},
        "owasp_distribution": {},
        "cwe_distribution": {},
        "verification_notes": [],
    }


def _verified_finding_to_postprocess_input(vf: Dict[str, Any]) -> Dict[str, Any]:
    """Map verified finding shape to the format expected by apply_deterministic_postprocess."""
    return {
        "title": vf.get("title", ""),
        "category": vf.get("category", ""),
        "severity_raw": vf.get("severity_label", "info"),
        "severity_label": vf.get("severity_label", "info"),
        "file_path": vf.get("file_path", ""),
        "line": int(vf.get("line") or 0),
        "description": vf.get("description", ""),
        "exploit_scenario": vf.get("exploit_scenario", ""),
        "evidence": vf.get("evidence", []),
        "recommendation": vf.get("recommendation", ""),
        "owasp": vf.get("owasp"),
        "cwe": vf.get("cwe"),
        "confidence": vf.get("confidence"),
    }


def _apply_verifier_overrides(
    verified_findings: List[Dict[str, Any]],
    deterministic_findings: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    Apply verifier override handling: preserve verified_exploitability and severity
    from verification stage; ensure canonical_id and stable sort.
    """
    by_canonical: Dict[str, Dict[str, Any]] = {}
    for f in deterministic_findings.get("findings") or []:
        cid = f.get("canonical_id") or canonical_finding_id(f.get("file_path"), f.get("line"), f.get("category"))
        by_canonical[cid] = dict(f)

    result: List[Dict[str, Any]] = []
    for vf in verified_findings or []:
        fp = normalize_file_path(vf.get("file_path"))
        line = int(vf.get("line") or 0)
        cat = str(vf.get("category") or "").strip().lower()
        cid = canonical_finding_id(fp, line, cat)
        base = by_canonical.get(cid)
        if base is None:
            base = _verified_finding_to_postprocess_input(vf)
            base["canonical_id"] = cid
            base["severity_label"] = normalize_severity_label(vf.get("severity_label"))
            base["severity_score"] = severity_score(base["severity_label"])
        base["verified_exploitability"] = vf.get("verified_exploitability", True)
        result.append(base)

    result.sort(
        key=lambda f: (
            -int(f.get("severity_score") or 0),
            str(f.get("category") or ""),
            str(f.get("file_path") or ""),
            int(f.get("line") or 0),
            str(f.get("canonical_id") or ""),
        )
    )
    return result


def _extract_text_from_sdk_message(message: Any) -> str:
    """Extract concatenated text from an SDK message (e.g. AssistantMessage, ResultMessage)."""
    if message is None:
        return ""
    # ResultMessage carries the final assistant reply in .result (string)
    if hasattr(message, "result") and isinstance(message.result, str) and message.result.strip():
        return message.result.strip()
    if hasattr(message, "content") and isinstance(message.content, list):
        parts = []
        for block in message.content:
            if hasattr(block, "text"):
                parts.append(str(block.text))
            elif hasattr(block, "content"):
                parts.append(str(block.content))
        return "\n".join(parts)
    return str(message)


def _usage_get(u: Any, key: str, default: Any = None) -> Any:
    """Get a usage field from either a dict or an object (e.g. SDK usage)."""
    if u is None:
        return default
    if isinstance(u, dict):
        return u.get(key, default)
    return getattr(u, key, default)


def _extract_usage_from_message(message: Any) -> Optional[Dict[str, Any]]:
    """
    Extract usage and cost from an SDK message (e.g. ResultMessage).
    Handles usage as dict or object. Returns None if no usage.
    """
    if message is None or not getattr(message, "usage", None):
        return None
    u = message.usage
    input_tokens = _usage_get(u, "input_tokens") or 0
    output_tokens = _usage_get(u, "output_tokens") or 0
    cache_creation = _usage_get(u, "cache_creation_input_tokens") or 0
    cache_read = _usage_get(u, "cache_read_input_tokens") or 0
    total_cost = _usage_get(message, "total_cost_usd")
    if total_cost is None and u is not None:
        total_cost = _usage_get(u, "total_cost_usd")
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_creation_input_tokens": cache_creation,
        "cache_read_input_tokens": cache_read,
        "total_cost_usd": total_cost,
    }


def _log_sdk_message(message: Any) -> None:
    """Log every SDK message to the logger so agent messages appear in logs."""
    if message is None:
        return
    msg_type = type(message).__name__
    text = _extract_text_from_sdk_message(message)
    if text:
        for line in text.splitlines():
            logger.info("[SDK %s] %s", msg_type, line)
    else:
        logger.info("[SDK %s] %s", msg_type, str(message)[:500])
    usage_dict = _extract_usage_from_message(message)
    if usage_dict:
        inp = usage_dict["input_tokens"]
        out = usage_dict["output_tokens"]
        cache_creation = usage_dict["cache_creation_input_tokens"]
        cache_read = usage_dict["cache_read_input_tokens"]
        total_in = inp + cache_creation + cache_read
        logger.info(
            "[SDK %s] usage: input_tokens=%s cache_creation_input_tokens=%s cache_read_input_tokens=%s "
            "output_tokens=%s total_input_effective=%s cost_usd=%s",
            msg_type,
            inp,
            cache_creation,
            cache_read,
            out,
            total_in,
            usage_dict.get("total_cost_usd", "N/A"),
        )


def _is_report_candidate(obj: Any) -> bool:
    """True if dict has the meta-orchestrator final output."""
    return isinstance(obj, dict) and "architecture_mermaid" in obj and "validated_deduplicated_threat_model" in obj


def normalize_verified_findings_key(data: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure both 'findings' and 'verified_findings' keys are present when either exists,
    and normalize all fields so the frontend always receives the canonical shape.
    """
    if "verified_findings" in data and "findings" not in data:
        data["findings"] = data["verified_findings"]
    elif "findings" in data and "verified_findings" not in data:
        data["verified_findings"] = data["findings"]

    findings_list = data.get("findings")
    if not isinstance(findings_list, list):
        return data

    for finding in findings_list:
        if not isinstance(finding, dict):
            continue

        if not finding.get("severity") and finding.get("severity_label"):
            finding["severity"] = finding["severity_label"]
        elif not finding.get("severity") and finding.get("severity_raw"):
            finding["severity"] = finding["severity_raw"]

        if not finding.get("locations") and finding.get("file_path"):
            line = finding.get("line")
            lines_str = f"{line}-{line}" if line is not None else None
            loc: Dict[str, Any] = {"file": finding["file_path"]}
            if lines_str:
                loc["lines"] = lines_str
            finding["locations"] = [loc]

        if not finding.get("fix"):
            fix_val = finding.get("remediation") or finding.get("recommended_fix") or finding.get("recommendation")
            if fix_val:
                finding["fix"] = fix_val

        if not finding.get("threat_description") and finding.get("description"):
            finding["threat_description"] = finding["description"]

    return data


def _load_artifacts_from_analysis_folder(
    project_id: int,
    org_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Load the 2 JSON artifacts from the analysis folder (only 3 files: architecture.mmd,
    threat_model.json, validated_deduplicated_threat_model.json). Returns a dict with
    threat_model and validated_deduplicated_threat_model; unreadable or malformed files yield None.
    """
    root = analysis_root(project_id, org_id=org_id)
    out: Dict[str, Any] = {
        "threat_model": None,
        "validated_deduplicated_threat_model": None,
    }
    for key, filename in (
        ("threat_model", "threat_model.json"),
        ("validated_deduplicated_threat_model", "validated_deduplicated_threat_model.json"),
    ):
        path = root / filename
        if not path.is_file():
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                # Normalize verified_findings↔findings key so all consumers see both.
                if key == "validated_deduplicated_threat_model":
                    normalize_verified_findings_key(data)
                out[key] = data
        except (OSError, json.JSONDecodeError) as e:
            logger.debug("Could not load %s: %s", path, e)
    return out


def _extract_report_json_from_text(text: str) -> Optional[Dict[str, Any]]:
    """
    Extract a JSON report object from SDK response text.
    Looks for JSON objects containing the expected meta-orchestrator output keys.
    Returns None if no valid report JSON found.
    """
    if not text or not text.strip():
        return None

    # Try to find JSON object in the text
    # Look for patterns like {...} that might contain our report

    # First, try to parse the entire text as JSON
    try:
        data = json.loads(text.strip())
        if _is_report_candidate(data):
            return data
    except json.JSONDecodeError:
        pass

    # Try to find JSON blocks in the text (e.g., within markdown code blocks)
    json_pattern = re.compile(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", re.DOTALL)
    matches = json_pattern.findall(text)

    for match in matches:
        try:
            data = json.loads(match)
            if _is_report_candidate(data):
                return data
        except json.JSONDecodeError:
            continue

    return None


def _ensure_autofix_workspace_env(project_id: int, org_id: Optional[int] = None) -> None:
    """
    AutoFix resolves finding paths via PROJECT_ANALYSIS_PROJECT_ROOT + repos/;
    align with the same project_workspace/<id> root the orchestrator uses.
    """
    root = project_root(project_id, org_id=org_id)
    os.environ["PROJECT_ANALYSIS_PROJECT_ROOT"] = str(root.resolve())
    if org_id is not None:
        os.environ["PROJECT_ANALYSIS_ORG_ID"] = str(org_id)
    else:
        os.environ.pop("PROJECT_ANALYSIS_ORG_ID", None)


def _ensure_analysis_workspace_env(project_id: int, org_id: Optional[int] = None) -> None:
    """Align MCP artifact tools and AutoFix with the same org-scoped workspace paths."""
    _ensure_autofix_workspace_env(project_id, org_id=org_id)


async def _run_scanner_stage(
    project_id: int,
    cloned_repos: List[Dict[str, Any]],
    org_id: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Run all security scanners in parallel against cloned repos."""
    try:
        from project_analysis.Auto.scanner_stage import (
            run_all_scanners,
            save_unified_findings,
        )
    except ImportError as exc:
        logger.debug("Scanner stage not available: %s", exc)
        return None

    output_dir = scanner_findings_root(project_id, org_id=org_id)
    output_dir.mkdir(parents=True, exist_ok=True)

    combined_engine_findings: List[Dict[str, Any]] = []
    total_unified = 0

    for repo_info in cloned_repos or []:
        codebase_path = repo_info.get("codebase_path", "")
        if not codebase_path:
            continue
        repo_path = Path(codebase_path)
        if not repo_path.is_dir():
            logger.warning("Scanner stage: repo path not found: %s", repo_path)
            continue

        repo_name = repo_info.get("full_name", "")
        commit_sha = repo_info.get("commit_sha", "")

        try:
            result = await run_all_scanners(
                repo_path=repo_path,
                output_dir=output_dir,
                repo=repo_name,
                commit_sha=commit_sha,
            )
            combined_engine_findings.extend(result.engine_findings)
            total_unified += len(result.unified_findings)

            if result.unified_findings:
                save_unified_findings(
                    result.unified_findings,
                    unified_findings_path(project_id, org_id=org_id),
                )
        except Exception as exc:
            logger.warning("Scanner stage failed for %s: %s", repo_name, exc, exc_info=True)

    logger.info(
        "Scanner stage finished: %d unified findings across %d repos",
        total_unified,
        len(cloned_repos or []),
    )
    return {
        "engine_findings": combined_engine_findings,
        "unified_count": total_unified,
    }


async def _resolve_github_client(
    org_id: Optional[int],
    cloned_repos: List[Dict[str, Any]],
):
    """Resolve a GitHub client from the platform integration when available."""
    if org_id is None:
        return None
    repo_full_name = ""
    base_branch = "main"
    for repo in cloned_repos:
        full_name = repo.get("full_name", "")
        if full_name:
            repo_full_name = full_name
            base_branch = repo.get("branch") or repo.get("default_branch") or "main"
            break
    if not repo_full_name:
        logger.warning("No repo full_name found in cloned_repos; GitHub client unavailable for AutoFix PRs.")
        return None
    try:
        from project_analysis.Auto.github.client import GitHubClient
        from project_analysis.Auto.github.credentials import GitHubCredentialProvider

        creds = await GitHubCredentialProvider().get_credentials(
            org_id,
            repo_full_name,
            base_branch,
        )
        return GitHubClient(creds)
    except Exception as exc:
        logger.warning(
            "Could not resolve GitHub client for AutoFix PRs (org_id=%s repo=%s): %s",
            org_id,
            repo_full_name,
            exc,
        )
        return None


def _require_valid_analysis_outputs(
    project_id: int,
    org_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Require the three allowed analysis outputs to exist and the two JSON files to
    be present as JSON objects.
    """
    root = analysis_root(project_id, org_id=org_id)
    architecture_path = root / "architecture.mmd"
    if not architecture_path.is_file():
        raise ProjectAnalysisAgentError("architecture.mmd was not saved to the analysis folder.")
    architecture_mermaid = architecture_path.read_text(encoding="utf-8").strip()
    if not architecture_mermaid:
        raise ProjectAnalysisAgentError("architecture.mmd is empty.")

    allowed_files = analysis_folder_allowed_filenames()
    extra_files = sorted(
        child.name
        for child in root.iterdir()
        if (
            child.is_file()
            and child.name not in allowed_files
            and re.fullmatch(r"pr_analysis_threat_model_\d+\.json", child.name) is None
        )
        or (child.is_dir() and child.name not in ANALYSIS_FOLDER_ALLOWED_DIRS)
    )
    if extra_files:
        raise ProjectAnalysisAgentError(f"Unexpected files found in analysis folder: {extra_files}")

    artifacts = _load_artifacts_from_analysis_folder(project_id, org_id=org_id)
    if artifacts.get("threat_model") is None:
        raise ProjectAnalysisAgentError("threat_model.json is missing or malformed.")
    if artifacts.get("validated_deduplicated_threat_model") is None:
        raise ProjectAnalysisAgentError("validated_deduplicated_threat_model.json is missing or malformed.")
    artifacts["architecture_mermaid"] = architecture_mermaid
    return artifacts


def _load_report_from_analysis_folder(project_id: int) -> Optional[Dict[str, Any]]:
    """
    Load the combined report from the analysis folder if the agent saved it there
    (e.g. threat_model.json with system_graph, architecture, supervisor_aggregate,
    verified_threat_model). Used when extraction from SDK response text fails.
    """
    root = analysis_root(project_id)
    for filename in ("threat_model.json",):
        path = root / filename
        if not path.is_file():
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if _is_report_candidate(data):
                return data
            # threat_model.json might nest report under a key
            if isinstance(data, dict):
                for key in ("system_graph", "architecture", "verified_threat_model"):
                    if key in data and isinstance(data.get(key), dict):
                        return data
        except (OSError, json.JSONDecodeError) as e:
            logger.debug("Could not load %s: %s", path, e)
    return None


def _normalize_threat_model_to_findings_format(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalize threat_model.json to the canonical {metadata, findings} format.

    The Threat Modeler system prompt outputs supervisor_aggregate.v1 JSON with
    an `aggregated_findings` key, while the pipeline (Stage 4 / verification)
    expects the file-format schema: {metadata, findings}.  When the two schemas
    differ, _ensure_threat_model_json used to overwrite a valid (but wrongly
    formatted) file with an empty placeholder — producing 0 findings.

    This function converts supervisor_aggregate format → file format so Stage 4
    always receives a properly-shaped threat model.
    """
    if "findings" in data:
        return data  # already canonical

    # supervisor_aggregate.v1 uses aggregated_findings
    agg = data.get("aggregated_findings")
    if isinstance(agg, list):
        logger.info(
            "Normalizing threat_model from supervisor_aggregate format "
            "(%d aggregated_findings) to canonical findings format.",
            len(agg),
        )
        return {
            "metadata": {
                "generated_at": data.get("generated_at", _utc_iso()),
                "repositories": data.get("repos", []),
                "total_findings": len(agg),
            },
            "findings": agg,
        }

    # Unknown format — return as-is and let the caller handle it
    return data


def _increment_fallback_counter(stage: str) -> None:
    """Increment a Prometheus/Celery counter for stage fallback events.

    This makes fallback-writer invocations observable in dashboards so we can
    monitor the failure-mask rate in production and catch parity regressions.

    The counter name is: project_analysis_stage_fallback_total{stage="3"|"4"}
    Falls back silently to a structured log if prometheus_client is unavailable.
    """
    try:
        from prometheus_client import Counter  # type: ignore[import-untyped]

        _c = Counter(
            "project_analysis_stage_fallback_total",
            "Number of times a stage fallback writer fired (indicates stage failure)",
            ["stage"],
        )
        _c.labels(stage=stage).inc()
    except Exception:
        pass  # prometheus_client not installed or already registered — log only
    logger.warning(
        "FALLBACK_WRITER_FIRED stage=%s — this run does not count for parity comparison",
        stage,
    )


def _ensure_threat_model_json(project_id: int, org_id: Optional[int] = None) -> None:
    """
    Write a minimal valid threat_model.json if Stage 3 failed to produce one.
    This allows Stage 4 (Verification) and final validation to complete even
    when the Threat Modeler agent timed out or crashed without saving its output.

    Also normalises supervisor_aggregate.v1 format (aggregated_findings) to the
    canonical file format (findings) in-place so Stage 4 always gets a proper
    threat model regardless of which JSON schema the LLM chose.
    """
    root = analysis_root(project_id, org_id=org_id)
    path = root / "threat_model.json"
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                # Accept supervisor_aggregate format too — normalise in-place
                if "findings" in data:
                    return  # already canonical, nothing to do
                if "aggregated_findings" in data:
                    normalised = _normalize_threat_model_to_findings_format(data)
                    with open(path, "w", encoding="utf-8") as fw:
                        json.dump(normalised, fw, indent=2)
                    logger.info(
                        "Normalised threat_model.json from supervisor_aggregate format "
                        "for project_id=%s (%d findings).",
                        project_id,
                        len(normalised.get("findings", [])),
                    )
                    return
        except (OSError, json.JSONDecodeError):
            pass  # fall through to overwrite with minimal placeholder

    logger.warning(
        "threat_model.json missing or invalid after Stage 3 for project_id=%s — "
        "writing minimal placeholder so pipeline can complete. "
        "This run DOES NOT count for parity comparison (fallback_used=true).",
        project_id,
    )
    _increment_fallback_counter(stage="3")
    minimal: Dict[str, Any] = {
        "metadata": {
            "generated_at": _utc_iso(),
            "repositories": [],
            "total_findings": 0,
            "fallback_used": True,
            "fallback_reason": (
                "Stage 3 (Threat Modeler) did not produce threat_model.json within the allowed "
                "time or produced an unrecognized format. This is a placeholder artifact."
            ),
        },
        "findings": [],
    }
    try:
        root.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(minimal, f, indent=2)
        logger.info("Wrote minimal threat_model.json placeholder for project_id=%s", project_id)
    except OSError as exc:
        logger.error("Failed to write minimal threat_model.json for project_id=%s: %s", project_id, exc)


def _ensure_validated_threat_model_json(
    project_id: int,
    threat_model: Optional[Dict[str, Any]] = None,
    org_id: Optional[int] = None,
) -> None:
    """
    Write a valid validated_deduplicated_threat_model.json if Stage 4 (Verification Engine)
    failed to produce one (timeout, agent error, or tool failure).

    When threat_model is provided the pre-verification findings are promoted as-is so the
    pipeline returns real findings rather than an empty placeholder.  The schema written here
    is the same structure the Verification Engine would produce (verified_threat_model.v1),
    with the addition of a ``metadata`` key for AutoFix and logging compatibility.
    """
    root = analysis_root(project_id, org_id=org_id)
    path = root / "validated_deduplicated_threat_model.json"
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                # Normalize verified_findings↔findings so all consumers see both keys.
                normalize_verified_findings_key(data)
                vf = data.get("findings") or []
                raw_findings = list((threat_model or {}).get("findings", []))
                # Verifier may save an empty file after loop-stop; promote Stage 3 findings.
                if not vf and raw_findings:
                    logger.warning(
                        "validated_deduplicated_threat_model.json has 0 findings but "
                        "threat_model has %d for project_id=%s — promoting via fallback.",
                        len(raw_findings),
                        project_id,
                    )
                elif vf or not raw_findings:
                    needs_write = False
                    if "metadata" not in data:
                        data["metadata"] = {
                            "generated_at": _utc_iso(),
                            "total_findings": len(vf),
                        }
                        needs_write = True
                    if needs_write:
                        try:
                            with open(path, "w", encoding="utf-8") as fw:
                                json.dump(data, fw, indent=2)
                            logger.info(
                                "Patched validated_deduplicated_threat_model.json for project_id=%s (%d findings).",
                                project_id,
                                len(vf),
                            )
                        except OSError as exc:
                            logger.warning(
                                "Could not patch validated_deduplicated_threat_model.json for project_id=%s: %s",
                                project_id,
                                exc,
                            )
                    return
        except (OSError, json.JSONDecodeError):
            pass  # fall through and write fallback

    logger.warning(
        "validated_deduplicated_threat_model.json missing or invalid after Stage 4 "
        "for project_id=%s — writing fallback from pre-verification threat model. "
        "This run DOES NOT count for parity comparison (fallback_used=true).",
        project_id,
    )
    _increment_fallback_counter(stage="4")

    # Promote threat model findings as verified (conservative: keep all, no rejections)
    findings = list((threat_model or {}).get("findings", []))
    fallback: Dict[str, Any] = {
        "schema_version": "verified_threat_model.v1",
        "metadata": {
            "generated_at": _utc_iso(),
            "total_findings": len(findings),
            "fallback_used": True,
            "fallback_reason": (
                "Verification Engine did not produce output within the allowed time. "
                "Findings are carried over from the threat model without independent verification."
            ),
        },
        "findings": findings,
        "verified_findings": findings,
        "risk_summary": {"total_findings": len(findings)},
        "owasp_distribution": {},
        "cwe_distribution": {},
    }
    try:
        root.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(fallback, f, indent=2)
        logger.info(
            "Wrote fallback validated_deduplicated_threat_model.json for project_id=%s "
            "(%d findings promoted from threat model without verification).",
            project_id,
            len(findings),
        )
    except OSError as exc:
        logger.error(
            "Failed to write fallback validated_deduplicated_threat_model.json for project_id=%s: %s",
            project_id,
            exc,
        )


async def _run_deterministic_pipeline_async(
    project_id: int,
    project_dir: str,
    cloned_repos: List[Dict[str, Any]],
    runtime_configs: List[Dict[str, Any]],
    initial_edges: Optional[List[Dict[str, Any]]] = None,
    org_id: Optional[int] = None,
    fast_mode: bool = True,
) -> tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """
    Run the project analysis pipeline using a deterministic Python pipeline.

    Replaces the LLM Meta Orchestrator with Python-driven stage sequencing:
    - Stage 1 (Runtime Config) + Python manifest build run in parallel
    - Stages 2, 3, 4 run sequentially in Python (no LLM coordinator overhead)
    - Each stage has a hard asyncio.wait_for timeout

    Saves: 10-15 minutes of Meta Orchestrator LLM overhead.

    Returns (report_or_None, usage_info_or_None).
    """
    from project_analysis.manifest_builder import build_semantic_manifest
    from project_analysis.pipeline_stages import (
        run_architecture_stage,
        run_runtime_config_stage,
        run_threat_modeler_stage,
        run_verification_stage,
    )

    import time as _time

    _pipeline_run_start = _time.monotonic()
    logger.info(
        "Deterministic pipeline starting for project_id=%s fast_mode=%s project_dir=%s",
        project_id,
        fast_mode,
        project_dir,
    )

    repo_paths = [r.get("codebase_path", "") for r in cloned_repos if r.get("codebase_path")]

    _vfs_mode: bool = len(repo_paths) == 0 and len(cloned_repos) > 0

    _manifest_semantic_llm: bool = os.getenv("MANIFEST_SEMANTIC_LLM", "off").strip().lower() in (
        "1",
        "true",
        "on",
        "yes",
    )

    if _vfs_mode:
        # Zero-clone: enumerate files via VCS API (VFS context must already be registered)
        from project_analysis.manifest_builder import build_vfs_manifest

        _manifest_coro = build_vfs_manifest(project_id, cloned_repos)
        logger.info(
            "Manifest: using VFS-based enumeration (zero-clone mode, %d repos, MANIFEST_SEMANTIC_LLM=%s)",
            len(cloned_repos),
            "on" if _manifest_semantic_llm else "off",
        )
    elif _manifest_semantic_llm:
        _manifest_coro = build_semantic_manifest(repo_paths)
        logger.info("Manifest: using semantic LLM-assisted categorization (MANIFEST_SEMANTIC_LLM=on)")
    else:
        from project_analysis.manifest_builder import build_manifest

        async def _build_manifest_async() -> dict:  # thin async wrapper
            return build_manifest(repo_paths)

        _manifest_coro = _build_manifest_async()
        logger.info("Manifest: using pure path-based manifest (MANIFEST_SEMANTIC_LLM=off, parity mode)")

    # Build manifest first so Stage 1 can use it for cache lookup.
    manifest = await _manifest_coro
    logger.info(
        "Manifest built: project_id=%s manifest_files=%s",
        project_id,
        manifest.get("_summary", {}).get("total_files", "?"),
    )

    # Stage 1: Runtime Config (with manifest-keyed cache).
    runtime_summary = await run_runtime_config_stage(
        project_id,
        project_dir,
        cloned_repos,
        runtime_configs,
        org_id=org_id,
        fast_mode=fast_mode,
        manifest=manifest,
    )
    logger.info("Stage 1 complete: project_id=%s", project_id)

    # Stage 2: Architecture (needs runtime_summary; pass manifest for skeleton_enrich mode)
    arch_mmd = await run_architecture_stage(
        project_id,
        project_dir,
        cloned_repos,
        runtime_summary,
        initial_edges=initial_edges,
        org_id=org_id,
        fast_mode=fast_mode,
        manifest=manifest,
    )
    logger.info(
        "Stage 2 complete: project_id=%s arch_mmd_len=%s",
        project_id,
        len(arch_mmd),
    )

    # Quality gate: architecture
    try:
        from project_analysis.pipeline_context import PipelineContext
        from project_analysis.quality_gates import check_architecture_gate

        _pipeline_ctx = PipelineContext(scope=None, correlation_id=str(project_id))
        _arch_verdict = check_architecture_gate(arch_mmd, manifest=manifest, correlation_id=str(project_id))
        if not _arch_verdict.passed:
            _pipeline_ctx.mark_degraded("architecture")
            logger.warning(
                "Stage 2 quality gate FAILED for project_id=%s (marked degraded): %s",
                project_id,
                _arch_verdict.errors,
            )
        else:
            logger.debug("Stage 2 quality gate passed for project_id=%s", project_id)
    except Exception as _qg_exc:
        _pipeline_ctx = None
        logger.debug("Architecture quality gate check failed (non-fatal): %s", _qg_exc)

    # Stage 3: Threat Modeler (Phase 1 eliminated by manifest injection)
    await run_threat_modeler_stage(
        project_id,
        project_dir,
        cloned_repos,
        arch_mmd=arch_mmd,
        runtime_summary=runtime_summary,
        manifest=manifest,
        fast_mode=fast_mode,
        org_id=org_id,
    )
    logger.info("Stage 3 complete: project_id=%s", project_id)

    # If Stage 3 failed to save threat_model.json (timeout / agent error), write a
    # minimal valid placeholder so Stage 4 and final validation can still complete.
    _ensure_threat_model_json(project_id, org_id=org_id)

    # Quality gate: threat model
    try:
        from project_analysis.quality_gates import check_threat_model_gate

        _tm_artifacts = _load_artifacts_from_analysis_folder(project_id, org_id=org_id)
        _raw_tm = _tm_artifacts.get("threat_model") or {}
        _tm_verdict = check_threat_model_gate(_raw_tm, correlation_id=str(project_id))
        if not _tm_verdict.passed:
            if _pipeline_ctx is not None:
                _pipeline_ctx.mark_degraded("threat_modeler")
            logger.warning(
                "Stage 3 quality gate FAILED for project_id=%s (marked degraded): %s",
                project_id,
                _tm_verdict.errors,
            )
        else:
            logger.debug("Stage 3 quality gate passed for project_id=%s", project_id)
    except Exception as _qg_exc:
        logger.debug("Threat model quality gate check failed (non-fatal): %s", _qg_exc)

    # Stage 4: Verification Engine
    threat_model: Optional[Dict[str, Any]] = None
    try:
        artifacts = _load_artifacts_from_analysis_folder(project_id, org_id=org_id)
        raw_threat_model = artifacts.get("threat_model")
        if raw_threat_model is not None:
            # Normalise in case _ensure_threat_model_json didn't already do so
            threat_model = _normalize_threat_model_to_findings_format(raw_threat_model)
    except Exception as exc:
        logger.warning("Could not load threat_model.json before Stage 4: %s", exc)

    # Filter out previously dismissed / known-FP findings before verification
    # so the verifier spends its budget on genuinely new candidates.
    # FP_MEMORY_ENABLED=off disables this for parity (old SDK had no FP memory).
    _fp_memory_enabled: bool = os.getenv("FP_MEMORY_ENABLED", "off").strip().lower() in ("1", "true", "on", "yes")
    threat_model_pre_filter = threat_model
    if threat_model is not None and _fp_memory_enabled:
        try:
            from project_analysis.fp_memory import filter_known_fps

            original_count = len(threat_model.get("findings", []))
            filtered_findings = filter_known_fps(project_id, threat_model.get("findings", []))
            if len(filtered_findings) < original_count:
                logger.info(
                    "FP memory filter: removed %d known-FP findings for project_id=%s (%d → %d)",
                    original_count - len(filtered_findings),
                    project_id,
                    original_count,
                    len(filtered_findings),
                )
                threat_model = dict(threat_model)
                threat_model["findings"] = filtered_findings
        except Exception as exc:
            logger.warning("FP memory filter failed for project_id=%s (continuing): %s", project_id, exc)
    elif not _fp_memory_enabled:
        logger.debug("FP memory filter skipped for project_id=%s (FP_MEMORY_ENABLED=off)", project_id)

    await run_verification_stage(
        project_id,
        project_dir,
        threat_model,
        arch_mmd,
        org_id=org_id,
        fast_mode=fast_mode,
    )
    logger.info("Stage 4 complete: project_id=%s", project_id)

    # If Stage 4 failed to save validated_deduplicated_threat_model.json (timeout / agent
    # error / tool failure), write a fallback so the pipeline can complete.  The fallback
    # promotes pre-verification findings as-is; it also patches in a ``metadata`` key when
    # the verifier did save the file but used the raw verified_threat_model.v1 schema that
    # omits ``metadata``, which AutoFix and logging rely on.
    _ensure_validated_threat_model_json(project_id, threat_model, org_id=org_id)

    # Quality gate: validated threat model
    try:
        from project_analysis.quality_gates import check_validated_model_gate

        _val_artifacts = _load_artifacts_from_analysis_folder(project_id, org_id=org_id)
        _val_tm = _val_artifacts.get("validated_deduplicated_threat_model") or {}
        _raw_count = len((threat_model or {}).get("findings", []))
        _val_verdict = check_validated_model_gate(
            _val_tm, raw_threat_model_count=_raw_count, correlation_id=str(project_id)
        )
        if not _val_verdict.passed:
            if _pipeline_ctx is not None:
                _pipeline_ctx.mark_degraded("verification")
            logger.warning(
                "Stage 4 quality gate FAILED for project_id=%s (marked degraded): %s",
                project_id,
                _val_verdict.errors,
            )
        else:
            logger.debug("Stage 4 quality gate passed for project_id=%s", project_id)
    except Exception as _qg_exc:
        logger.debug("Validated model quality gate check failed (non-fatal): %s", _qg_exc)

    # After verification, persist any findings the verifier rejected so they
    # won't surface again on the next run. Skipped when FP memory is disabled (parity mode).
    if _fp_memory_enabled:
        try:
            validated_artifacts = _load_artifacts_from_analysis_folder(project_id, org_id=org_id)
            validated_model = validated_artifacts.get("validated_deduplicated_threat_model")
            if threat_model_pre_filter is not None and validated_model is not None:
                import asyncio as _asyncio

                loop = _asyncio.get_event_loop()
                from project_analysis.fp_memory import persist_verification_rejections

                await loop.run_in_executor(
                    None,
                    persist_verification_rejections,
                    project_id,
                    threat_model_pre_filter,
                    validated_model,
                )
        except Exception as exc:
            logger.warning(
                "Failed to persist verification rejections for project_id=%s (non-fatal): %s",
                project_id,
                exc,
            )

    # Emit per-stage cost breakdown to logs (best-effort, non-blocking).
    _stage_cost_summary: dict = {}
    try:
        from project_analysis.stage_cost_summary import log_stage_cost_summary as _log_costs

        _stage_cost_summary = await _log_costs(project_id, _pipeline_run_start)
    except Exception as _cost_exc:
        logger.debug("stage_cost_summary failed (non-fatal): %s", _cost_exc)

    # Write analysis_run_metadata.json summarising quality status and fallback use.
    # This is informational and must not block the pipeline.
    try:
        from project_analysis.analysis_quality import summarize_and_persist as _summarize_quality

        _quality_report = _summarize_quality(
            project_id,
            org_id=org_id,
            extra=_stage_cost_summary if _stage_cost_summary else None,
        )
        logger.info(
            "Pipeline quality summary for project_id=%s: status=%s fallback=%s degraded_stages=%s",
            project_id,
            _quality_report.quality_status,
            _quality_report.fallback_used,
            _quality_report.degraded_stages,
        )
        if _quality_report.quality_status == "failed":
            logger.warning(
                "Pipeline produced a FAILED quality result for project_id=%s — "
                "fallback_stage=%s fallback_reason=%s",
                project_id,
                _quality_report.fallback_stage,
                _quality_report.fallback_reason,
            )
        elif _quality_report.quality_status == "degraded":
            logger.warning(
                "Pipeline produced a DEGRADED quality result for project_id=%s — "
                "degraded_stages=%s degraded_reason=%s",
                project_id,
                _quality_report.degraded_stages,
                _quality_report.degraded_reason,
            )
    except Exception as _qr_exc:
        logger.warning("Could not write quality report for project_id=%s (non-fatal): %s", project_id, _qr_exc)

    # Artifacts are saved to disk by stage agents; return None for usage
    # (usage is logged per-stage inside pipeline_stages.py)
    return (None, None)


class MetaOrchestratorAgent:
    """
    Orchestrator for the staged execution model: meta → architecture → threat supervisor
    → sub-agents → verifier. Enforces schema validation before advancing; integrates
    deterministic postprocess and verifier override handling.
    """

    def __init__(self) -> None:
        pass

    async def run(
        self,
        project_id: int,
        cloned_repos: List[Dict[str, Any]],
        runtime_configs: Optional[List[Dict[str, Any]]] = None,
        initial_edges: Optional[List[Dict[str, Any]]] = None,
        analysis_cwd: Optional[str] = None,
        use_fallback: Optional[bool] = None,
        workflow_id: Optional[str] = None,
        org_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute the analysis pipeline via Claude Agent SDK. Produces system_graph,
        architecture, supervisor_aggregate, verified_threat_model, then applies
        deterministic postprocess. When use_fallback is False (default), raises
        on SDK failure or missing report unless PROJECT_ANALYSIS_USE_FALLBACK=1.
        """
        from observability.ai_observability import AIWorkflowTracker

        with AIWorkflowTracker(
            "meta_orchestrator",
            job_id=str(project_id),
            metadata={"project_id": project_id},
        ):
            return await self._run_impl(
                project_id=project_id,
                cloned_repos=cloned_repos,
                runtime_configs=runtime_configs,
                initial_edges=initial_edges,
                analysis_cwd=analysis_cwd,
                use_fallback=use_fallback,
                org_id=org_id,
            )

    async def _run_impl(
        self,
        project_id: int,
        cloned_repos: List[Dict[str, Any]],
        runtime_configs: Optional[List[Dict[str, Any]]] = None,
        initial_edges: Optional[List[Dict[str, Any]]] = None,
        analysis_cwd: Optional[str] = None,
        use_fallback: Optional[bool] = None,
        org_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Internal implementation (called from run() under the AIWorkflowTracker span)."""
        await asyncio.sleep(0)  # yield for async compatibility
        runtime_configs = runtime_configs or []
        initial_edges = initial_edges or []
        if use_fallback is None:
            use_fallback = USE_FALLBACK_ARTIFACTS
        self.org_id = org_id
        # Keep the SDK confined to the per-project workspace root so hooks can
        # allow relative navigation within the analysis tree without starting in
        # the repos subdirectory.
        project_dir = analysis_cwd or str(project_root(project_id, org_id=org_id))
        _ensure_analysis_workspace_env(project_id, org_id=org_id)
        logger.info(
            "Project analysis run started for project_id=%s, project_root=%s, use_fallback=%s",
            project_id,
            project_dir,
            use_fallback,
        )

        fast_mode = os.getenv("PROJECT_ANALYSIS_FULL_MODE", "").strip().lower() not in ("1", "true", "yes")
        sdk_task = _run_deterministic_pipeline_async(
            project_id,
            project_dir,
            cloned_repos,
            runtime_configs,
            initial_edges,
            org_id=org_id,
            fast_mode=fast_mode,
        )
        scanner_task = _run_scanner_stage(project_id, cloned_repos, org_id=org_id)
        (raw, sdk_usage), scanner_output = await asyncio.gather(sdk_task, scanner_task)
        artifacts: Optional[Dict[str, Any]] = None
        artifact_error: Optional[ProjectAnalysisAgentError] = None
        try:
            artifacts = _require_valid_analysis_outputs(project_id, org_id=org_id)
        except ProjectAnalysisAgentError as exc:
            artifact_error = exc
            logger.info("Analysis outputs not ready yet for project_id=%s: %s", project_id, exc)

        # Preferred path: file outputs are present and valid, and remain the source of truth.
        if artifacts is not None:
            logger.info(
                "Processing valid file-based analysis outputs for project_id=%s",
                project_id,
            )
            system_graph = _minimal_system_graph(project_id, cloned_repos)
            verified_threat_model = _minimal_verified_threat_model(project_id)
            supervisor_aggregate = _minimal_supervisor_aggregate(project_id)
            validate_schema_or_raise("system_graph", system_graph)
            validate_schema_or_raise("verified_threat_model", verified_threat_model)
            validate_schema_or_raise("supervisor_aggregate", supervisor_aggregate)
            architecture = {
                "schema_version": SCHEMA_VERSION_ARCHITECTURE,
                "project_id": project_id,
                "mermaid": artifacts["architecture_mermaid"],
                "diagram_nodes": [],
                "diagram_edges": [],
                "trust_boundaries": [],
                "data_flows": [],
                "assumptions": [],
                "open_questions": [],
            }
            validate_schema_or_raise("architecture", architecture)
            deterministic_result = artifacts["validated_deduplicated_threat_model"]
            if scanner_output and scanner_output.get("engine_findings"):
                existing = deterministic_result.get("findings") or []
                deterministic_result = dict(deterministic_result)
                deterministic_result["findings"] = existing + scanner_output["engine_findings"]
                logger.info(
                    "Merged %d scanner findings into AutoFix payload (total: %d)",
                    len(scanner_output["engine_findings"]),
                    len(deterministic_result["findings"]),
                )
            # AutoFix is intentionally not run here — use POST
            # /project-analysis/projects/{id}/autofix/run (UI button) to start it.
            logger.info(
                "Project analysis run completed for project_id=%s, findings_count=%s, architecture_mermaid_len=%s",
                project_id,
                deterministic_result.get("metadata", {}).get("total_findings", 0),
                len(architecture.get("mermaid") or ""),
            )
            result = {
                "system_graph": system_graph,
                "architecture": architecture,
                "supervisor_aggregate": supervisor_aggregate,
                "verified_threat_model": verified_threat_model,
                "deterministic_findings": deterministic_result,
            }
            if sdk_usage:
                result["usage_sdk"] = sdk_usage
                result["total_cost_usd"] = sdk_usage.get("total_cost_usd")
            _persist_result_to_analysis_folder(project_id, result)
            return result

        # Legacy format or fallback: full report from agent or from analysis folder
        if raw and isinstance(raw, dict):
            logger.info("Claude Agent SDK produced report for project_id=%s; validating artifacts", project_id)
            system_graph = _normalize_system_graph_edges(raw.get("system_graph"))
            architecture = raw.get("architecture")
            supervisor_aggregate = raw.get("supervisor_aggregate")
            verified_threat_model = raw.get("verified_threat_model")
        else:
            if not use_fallback:
                if artifact_error is not None:
                    raise artifact_error
                raise ProjectAnalysisAgentError(
                    "Agent execution did not produce a report. Set PROJECT_ANALYSIS_USE_FALLBACK=1 "
                    "to allow minimal artifacts in debug mode."
                )
            logger.warning(
                "Using minimal artifacts (fallback) for project_id=%s; "
                "set PROJECT_ANALYSIS_USE_FALLBACK=0 and fix SDK/agents to run real analysis.",
                project_id,
            )
            system_graph = None
            architecture = None
            supervisor_aggregate = None
            verified_threat_model = None

        if not system_graph:
            system_graph = _minimal_system_graph(project_id, cloned_repos)
        validate_schema_or_raise("system_graph", system_graph)

        if not architecture:
            architecture = _minimal_architecture(project_id)
        validate_schema_or_raise("architecture", architecture)

        if not supervisor_aggregate:
            supervisor_aggregate = _minimal_supervisor_aggregate(project_id)
        validate_schema_or_raise("supervisor_aggregate", supervisor_aggregate)

        if not verified_threat_model:
            verified_threat_model = _minimal_verified_threat_model(project_id)
        validate_schema_or_raise("verified_threat_model", verified_threat_model)

        verified_findings = verified_threat_model.get("verified_findings") or []
        to_postprocess = [_verified_finding_to_postprocess_input(v) for v in verified_findings]
        deterministic_result = apply_deterministic_postprocess(to_postprocess)
        final_findings = _apply_verifier_overrides(verified_findings, deterministic_result)
        deterministic_result["findings"] = final_findings
        deterministic_result["count"] = len(final_findings)
        if scanner_output and scanner_output.get("engine_findings"):
            deterministic_result["findings"] = final_findings + scanner_output["engine_findings"]
            deterministic_result["count"] = len(deterministic_result["findings"])
            logger.info(
                "Merged %d scanner findings into AutoFix payload (fallback path, total: %d)",
                len(scanner_output["engine_findings"]),
                deterministic_result["count"],
            )
        logger.info(
            "Project analysis run completed for project_id=%s, findings_count=%s, architecture_nodes=%s",
            project_id,
            deterministic_result.get("count", 0),
            len(architecture.get("diagram_nodes") or []),
        )

        result = {
            "system_graph": system_graph,
            "architecture": architecture,
            "supervisor_aggregate": supervisor_aggregate,
            "verified_threat_model": verified_threat_model,
            "deterministic_findings": deterministic_result,
        }
        if sdk_usage:
            result["usage_sdk"] = sdk_usage
            result["total_cost_usd"] = sdk_usage.get("total_cost_usd")
        _persist_result_to_analysis_folder(project_id, result)

        # ── Brain bridge (additive; BRAIN_ENABLED-gated) ──
        try:
            from services.brain_bridge import fork_emit_pa_atoms

            services = []
            for repo in cloned_repos or []:
                services.append(
                    {
                        "id": f"svc_{project_id}_{(repo.get('name') or repo.get('repo_full_name') or 'svc').replace('/', '_')}",
                        "name": repo.get("name") or repo.get("repo_full_name") or "service",
                        "repo": repo.get("repo_full_name") or repo.get("name"),
                        "language": repo.get("primary_language"),
                    }
                )
            threats = []
            tm = verified_threat_model or {}
            findings = tm.get("findings") or tm.get("threats") or []
            for idx, thr in enumerate(findings):
                primary_loc = ((thr.get("locations") or [{}])[0]) if thr.get("locations") else {}
                categories = thr.get("categories") or []
                threats.append(
                    {
                        "id": thr.get("id") or f"finding_{idx}",
                        "title": thr.get("title"),
                        "severity": thr.get("severity"),
                        "category": (categories[0] if categories else None),
                        "categories": categories,
                        "archetype": thr.get("archetype"),
                        "cwe_id": thr.get("cwe_id") or thr.get("cwe"),
                        "mitre_id": thr.get("mitre_technique_id") or thr.get("mitre_id"),
                        "repo": thr.get("repo") or primary_loc.get("repo"),
                        "path": thr.get("path") or primary_loc.get("file"),
                        "lines": primary_loc.get("lines"),
                        "summary": (thr.get("summary") or thr.get("threat_description") or thr.get("description")),
                        "rationale": thr.get("rationale") or thr.get("evidence"),
                        "remediation": thr.get("remediation") or thr.get("fix"),
                        "exploit": thr.get("exploit"),
                        "impact": thr.get("impact"),
                        "confidence": thr.get("confidence", 0.6),
                    }
                )
            fork_emit_pa_atoms(
                {
                    "kind": "pa_run_complete",
                    "org_id": int(getattr(self, "org_id", 0) or result.get("org_id") or 0),
                    "source_run_id": str(project_id),
                    "services": services,
                    "data_stores": (system_graph or {}).get("data_stores") or [],
                    "trust_boundaries": (system_graph or {}).get("trust_boundaries") or [],
                    "threats": threats,
                    "event_time": datetime.now(timezone.utc).isoformat(),
                }
            )
        except Exception:
            logger.debug("brain pa fork-emit failed", exc_info=True)
        return result


def create_agent_runtime(
    project_id: Optional[int] = None,
    project_dir: Optional[str] = None,
    analysis_cwd: Optional[str] = None,
    cloned_repos: Optional[List[Dict[str, Any]]] = None,
    runtime_configs: Optional[List[Dict[str, Any]]] = None,
    starting_prompt: Optional[str] = None,
) -> None:
    """
    Creates and runs the agent runtime for project analysis (e.g. for CLI usage).
    For job-based runs, use MetaOrchestratorAgent.run() instead.
    cwd defaults to project_workspace/{project_id} when project_id is set,
    but may be overridden with analysis_cwd when callers need a custom root.
    """
    cloned_repos = cloned_repos or []
    runtime_configs = runtime_configs or []
    if project_dir is None and analysis_cwd is not None:
        project_dir = analysis_cwd
    if project_dir is None and project_id is not None:
        project_dir = str(project_root(project_id))
    cwd = project_dir or str(Path.cwd())
    pid = project_id or 0

    async def _run() -> None:
        await _run_deterministic_pipeline_async(
            project_id=pid,
            project_dir=cwd,
            cloned_repos=cloned_repos,
            runtime_configs=runtime_configs,
        )

    asyncio.run(_run())
