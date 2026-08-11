"""
PR Analysis orchestrator: direct parallel dispatch of 4 PR sub-agents.

Architecture:
  1. Pre-read changed files in Python (no LLM overhead for file loading).
  2. Build a scoped user message per sub-agent with pre-read content injected.
  3. Dispatch all 4 sub-agents in parallel via asyncio.gather (no LLM coordinator).
  4. Aggregate findings in Python and save the artifact once.

This replaces the previous approach where a PR Diff Analysis LLM coordinator
spawned sub-agents via Task, each sub-agent then re-reading files independently.
Target: 3-4 minutes end-to-end.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from project_analysis.constants import PR_ANALYSIS_ARTIFACT_FILENAME
from project_analysis.helpers.create_agents import create_pr_analysis_agents
from project_analysis.pr_canonical_schemas import (
    PR_THREAT_MODEL_FILE_SCHEMA,
    PR_THREAT_MODEL_OUTPUT_SCHEMA_PROMPT,
)
from project_analysis.workspace import analysis_root

logger = logging.getLogger(__name__)

# Truncate diff to avoid token limits
PR_DIFF_MAX_CHARS = 150_000
# Per sub-agent timeout — sub-agents already have pre-read content so 90 s is ample
PR_SUB_AGENT_TIMEOUT_SEC = 90.0
# Cap pre-read file content per file to keep prompts manageable
PR_FILE_CONTENT_MAX_CHARS = 8_000
# Maximum total pre-read content injected into a sub-agent prompt
PR_TOTAL_CONTENT_MAX_CHARS = 40_000

ALLOWED_PR_STATUSES = {"new", "introduced", "modified", "mitigated"}


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Diff parsing: extract changed file paths
# ---------------------------------------------------------------------------


def _extract_changed_files_from_diff(pr_diff: str) -> List[str]:
    """Return a deduplicated list of file paths mentioned in the unified diff."""
    paths: list[str] = []
    seen: set[str] = set()
    for line in pr_diff.splitlines():
        # Match both +++ and --- lines; strip a/ b/ prefixes
        if line.startswith("+++ ") or line.startswith("--- "):
            raw = line[4:].strip()
            if raw in ("/dev/null", ""):
                continue
            # Remove a/ and b/ git diff prefixes
            for prefix in ("a/", "b/"):
                if raw.startswith(prefix):
                    raw = raw[len(prefix) :]
                    break
            if raw not in seen:
                seen.add(raw)
                paths.append(raw)
    return paths


def _preread_files(project_dir: str, changed_paths: List[str]) -> Dict[str, str]:
    """Read file contents from disk. Returns {relative_path: content_or_error}."""
    contents: Dict[str, str] = {}
    root = Path(project_dir)
    for rel_path in changed_paths:
        abs_path = root / rel_path
        if not abs_path.is_file():
            # Try to find in any sub-directory (the diff path may be repo-relative)
            matches = list(root.rglob(Path(rel_path).name))
            if matches:
                abs_path = matches[0]
            else:
                contents[rel_path] = f"[File not found: {rel_path}]"
                continue
        try:
            text = abs_path.read_text(encoding="utf-8", errors="replace")
            if len(text) > PR_FILE_CONTENT_MAX_CHARS:
                text = text[:PR_FILE_CONTENT_MAX_CHARS] + f"\n... [truncated, full file is {len(text)} chars]"
            contents[rel_path] = text
        except OSError as e:
            contents[rel_path] = f"[Read error: {e}]"
    return contents


def _format_file_contents(file_contents: Dict[str, str], max_total: int = PR_TOTAL_CONTENT_MAX_CHARS) -> str:
    """Render pre-read files as a prompt block, capped at max_total chars."""
    parts: list[str] = []
    total = 0
    for path, content in file_contents.items():
        block = f"### {path}\n```\n{content}\n```\n"
        if total + len(block) > max_total:
            parts.append(f"### {path}\n[omitted — total pre-read budget exceeded]\n")
            break
        parts.append(block)
        total += len(block)
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Per-sub-agent user message builders
# ---------------------------------------------------------------------------


def _build_structural_user_message(
    pr_diff: str,
    file_contents: Dict[str, str],
    architecture_mermaid: str,
    repo_full_name: str,
    pr_number: int,
    base_branch: str,
) -> str:
    diff_preview = pr_diff[:PR_DIFF_MAX_CHARS]
    files_block = _format_file_contents(file_contents)
    return f"""You are the Diff Structural Impact sub-agent for PR #{pr_number} in {repo_full_name} (base: {base_branch}).

## Your task
Analyse the structural and architectural impact of the PR changes:
- New API endpoints, routes, or handlers introduced or modified
- Changes to authentication/authorization enforcement points
- Data model or schema changes affecting trust boundaries
- Cross-service API contract changes
- New external dependencies or integrations

Return a JSON array of findings. Each finding must follow the schema below.
Do NOT call save_pr_analysis_artifact; return your findings only.

## Pre-read changed files (do not call Read/Glob yourself for these)
{files_block}

## Architecture context
```
{architecture_mermaid[:4000] if architecture_mermaid else "(none)"}
```

## Git diff
```
{diff_preview}
```

{PR_THREAT_MODEL_OUTPUT_SCHEMA_PROMPT}

Return ONLY a JSON array of findings, no other text. Each finding must include: title, threat_description, categories, archetype, severity, confidence, locations, evidence, attack, exploit, impact, fix.
"""


def _build_threat_impact_user_message(
    pr_diff: str,
    file_contents: Dict[str, str],
    threat_findings: List[Dict[str, Any]],
    repo_full_name: str,
    pr_number: int,
    base_branch: str,
) -> str:
    diff_preview = pr_diff[:PR_DIFF_MAX_CHARS]
    files_block = _format_file_contents(file_contents)
    findings_sample = json.dumps(threat_findings[:30], indent=2)
    return f"""You are the Threat Impact Analysis sub-agent for PR #{pr_number} in {repo_full_name} (base: {base_branch}).

## Your task
Determine how the PR changes affect existing threats in the baseline threat model:
- Which existing threats are introduced/worsened (pr_status: "introduced" or "modified")
- Which existing threats are mitigated by the changes (pr_status: "mitigated")
- Any net-new threats not in the baseline

Only include findings that are CHANGED or NEW. Do not include unchanged findings.
Do NOT call save_pr_analysis_artifact; return your findings only.

## Pre-read changed files (do not call Read/Glob yourself for these)
{files_block}

## Baseline threat model findings (sample)
{findings_sample}

## Git diff
```
{diff_preview}
```

{PR_THREAT_MODEL_OUTPUT_SCHEMA_PROMPT}

Return ONLY a JSON array of findings, no other text.
"""


def _build_runtime_config_user_message(
    pr_diff: str,
    file_contents: Dict[str, str],
    repo_full_name: str,
    pr_number: int,
    base_branch: str,
) -> str:
    diff_preview = pr_diff[:PR_DIFF_MAX_CHARS]
    files_block = _format_file_contents(file_contents)
    return f"""You are the Runtime & Config Impact sub-agent for PR #{pr_number} in {repo_full_name} (base: {base_branch}).

## Your task
Identify security implications of runtime configuration changes:
- Environment variable additions, removals, or value changes
- Secrets, API keys, or credentials modified or exposed
- Security-relevant feature flags changed
- Deployment configuration changes (Docker, Kubernetes, CI/CD)
- Database connection or infrastructure changes

Do NOT call save_pr_analysis_artifact; return your findings only.

## Pre-read changed files (do not call Read/Glob yourself for these)
{files_block}

## Git diff
```
{diff_preview}
```

{PR_THREAT_MODEL_OUTPUT_SCHEMA_PROMPT}

Return ONLY a JSON array of findings, no other text.
"""


def _build_severity_reevaluation_user_message(
    pr_diff: str,
    file_contents: Dict[str, str],
    threat_findings: List[Dict[str, Any]],
    repo_full_name: str,
    pr_number: int,
    base_branch: str,
) -> str:
    diff_preview = pr_diff[:PR_DIFF_MAX_CHARS]
    files_block = _format_file_contents(file_contents)
    findings_sample = json.dumps(threat_findings[:20], indent=2)
    return f"""You are the Severity Re-evaluation sub-agent for PR #{pr_number} in {repo_full_name} (base: {base_branch}).

## Your task
Re-evaluate severity and confidence scores for existing findings in light of the PR changes:
- Has attack surface increased or decreased?
- Are compensating controls added or removed?
- Does the PR change exploitability or impact?

Only return findings whose severity or confidence score has CHANGED due to the PR.
Do NOT call save_pr_analysis_artifact; return your findings only.

## Pre-read changed files (do not call Read/Glob yourself for these)
{files_block}

## Baseline findings to re-evaluate (sample)
{findings_sample}

## Git diff
```
{diff_preview}
```

{PR_THREAT_MODEL_OUTPUT_SCHEMA_PROMPT}

Return ONLY a JSON array of findings, no other text.
"""


# ---------------------------------------------------------------------------
# Individual sub-agent runner
# ---------------------------------------------------------------------------


async def _run_single_pr_agent(
    agent_key: str,
    user_message: str,
    system_prompt: str,
    project_id: int,
    project_dir: str,
    model_alias: str = "agent_reasoner",
    timeout: float = PR_SUB_AGENT_TIMEOUT_SEC,
) -> List[Dict[str, Any]]:
    """Run a single PR sub-agent and extract the JSON findings array it returns."""
    from ai_runtime import agent_runtime
    from ai_runtime.schemas import AgentRequest, LLMCallMetadata

    request = AgentRequest(
        agent_key=agent_key,
        system_prompt=system_prompt,
        user_prompt=user_message,
        model_alias=model_alias,
        tools=["Read", "Glob", "Grep"],
        cwd=project_dir,
        metadata=LLMCallMetadata(
            project_id=str(project_id),
            feature_name="pr_analysis",
            agent_key=agent_key,
            pipeline_stage="pr_sub_agent",
            purpose=f"PR sub-agent: {agent_key}",
        ),
    )

    try:
        response = await asyncio.wait_for(
            agent_runtime.run(request),
            timeout=timeout,
        )
        result_text = response.result_text.strip()
        logger.info(
            "PR sub-agent %s completed: project_id=%s tokens=%s",
            agent_key,
            project_id,
            response.total_tokens,
        )
        return _extract_findings_from_text(result_text, agent_key)
    except asyncio.TimeoutError:
        logger.warning(
            "PR sub-agent %s timed out after %.0fs for project_id=%s",
            agent_key,
            timeout,
            project_id,
        )
        return []
    except Exception as exc:
        logger.exception(
            "PR sub-agent %s failed for project_id=%s: %s",
            agent_key,
            project_id,
            exc,
        )
        return []


def _extract_findings_from_text(text: str, agent_key: str) -> List[Dict[str, Any]]:
    """Extract a JSON array from sub-agent response text."""
    if not text:
        return []

    # Try direct JSON parse first
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return [f for f in parsed if isinstance(f, dict)]
        if isinstance(parsed, dict) and "findings" in parsed:
            return [f for f in parsed["findings"] if isinstance(f, dict)]
    except json.JSONDecodeError:
        pass

    # Extract the first JSON array from the text
    match = re.search(r"\[\s*\{.*?\}\s*\]", text, re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group())
            if isinstance(parsed, list):
                return [f for f in parsed if isinstance(f, dict)]
        except json.JSONDecodeError:
            pass

    logger.warning("PR sub-agent %s returned unparseable text (len=%d)", agent_key, len(text))
    return []


# ---------------------------------------------------------------------------
# Findings aggregation
# ---------------------------------------------------------------------------


def _should_keep_pr_finding(finding: Dict[str, Any]) -> bool:
    """Keep only findings that represent an actual PR-driven security change."""
    status = (
        str(finding.get("pr_status") or finding.get("status") or finding.get("impact_status") or "").strip().lower()
    )
    severity_change = str(finding.get("severity_change") or "").strip().lower()
    if status in {"unaffected", "unchanged"}:
        return False
    if severity_change == "unchanged" and not status:
        return False
    if not status:
        return True
    return status in ALLOWED_PR_STATUSES


def _deduplicate_findings(findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Remove duplicate findings by title (case-insensitive) keeping the highest severity."""
    severity_rank = {"critical": 5, "high": 4, "medium": 3, "low": 2, "info": 1}
    seen: Dict[str, Dict[str, Any]] = {}
    for finding in findings:
        title = str(finding.get("title", "")).strip().lower()
        if not title:
            # Use title-less findings as-is
            yield_key = f"__notitle_{len(seen)}"
            seen[yield_key] = finding
            continue
        if title not in seen:
            seen[title] = finding
        else:
            existing_rank = severity_rank.get(str(seen[title].get("severity", "")).lower(), 0)
            new_rank = severity_rank.get(str(finding.get("severity", "")).lower(), 0)
            if new_rank > existing_rank:
                seen[title] = finding
    return list(seen.values())


def _aggregate_pr_findings(
    results: List[Any],
    baseline_findings: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Merge findings from all 4 sub-agents, deduplicate, and filter to PR-relevant only."""
    all_findings: List[Dict[str, Any]] = []
    for result in results:
        if isinstance(result, list):
            all_findings.extend(result)
        elif isinstance(result, Exception):
            logger.warning("PR sub-agent raised exception: %s", result)

    filtered = [f for f in all_findings if isinstance(f, dict) and _should_keep_pr_finding(f)]
    return _deduplicate_findings(filtered)


def _build_pr_metadata(
    project_id: int,
    pr_number: int,
    repo_full_name: str,
    base_branch: str,
    finding_count: int,
) -> Dict[str, Any]:
    return {
        "project_id": project_id,
        "pr_number": pr_number,
        "repository": repo_full_name,
        "base_branch": base_branch,
        "analysis_timestamp": _utc_iso(),
        "total_findings": finding_count,
        "pipeline": "direct_parallel_dispatch",
    }


def _save_pr_artifact(project_id: int, artifact: Dict[str, Any], org_id: Optional[int] = None) -> Path:
    """Save the PR analysis artifact to disk."""
    root = analysis_root(project_id, org_id=org_id)
    root.mkdir(parents=True, exist_ok=True)
    path = root / PR_ANALYSIS_ARTIFACT_FILENAME
    with open(path, "w", encoding="utf-8") as f:
        json.dump(artifact, f, indent=2, ensure_ascii=False)
    logger.info("Saved PR analysis artifact to %s (%d findings)", path, len(artifact.get("findings", [])))
    return path


def _load_saved_pr_analysis_artifact(project_id: int, org_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Load the saved PR analysis artifact; this is the source of truth for results."""
    root = analysis_root(project_id, org_id=org_id)
    path = root / PR_ANALYSIS_ARTIFACT_FILENAME
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "metadata" in data and "findings" in data:
            findings = data.get("findings", [])
            filtered = [f for f in findings if isinstance(f, dict) and _should_keep_pr_finding(f)]
            result = dict(data)
            result["findings"] = filtered
            if isinstance(result.get("metadata"), dict):
                result["metadata"] = dict(result["metadata"])
                result["metadata"]["total_findings"] = len(filtered)
            return result
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("Failed to load %s: %s", path, e)
    return None


# ---------------------------------------------------------------------------
# Core async runner — direct parallel dispatch
# ---------------------------------------------------------------------------


async def _run_pr_analysis_parallel_async(
    project_id: int,
    project_dir: str,
    pr_diff: str,
    architecture_mermaid: str,
    threat_model: Dict[str, Any],
    validated_threat_model: Dict[str, Any],
    repo_full_name: str,
    pr_number: int,
    base_branch: str,
    org_id: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Run PR analysis using direct parallel sub-agent dispatch.

    Steps:
    1. Extract changed file paths from diff (Python).
    2. Pre-read file contents from disk (Python, parallel).
    3. Build per-sub-agent user messages with pre-read content injected.
    4. Dispatch 4 sub-agents in parallel via asyncio.gather.
    5. Aggregate findings in Python, save artifact, return.
    """
    logger.info(
        "Starting PR analysis (parallel dispatch): project_id=%s repo=%s pr=%s",
        project_id,
        repo_full_name,
        pr_number,
    )

    # Step 1: Extract changed file paths from the diff
    changed_paths = _extract_changed_files_from_diff(pr_diff)
    logger.info("PR #%s: %d changed files detected", pr_number, len(changed_paths))

    # Step 2: Pre-read changed files in Python
    loop = asyncio.get_event_loop()
    file_contents = await loop.run_in_executor(None, _preread_files, project_dir, changed_paths)
    logger.info("PR #%s: pre-read %d files", pr_number, len(file_contents))

    # Step 3: Load agent specs (system prompts) — unchanged from create_agents.py
    agent_specs = create_pr_analysis_agents()
    baseline_findings = (validated_threat_model or {}).get("findings", [])

    # Trim diff if too large
    diff_preview = (
        pr_diff if len(pr_diff) <= PR_DIFF_MAX_CHARS else pr_diff[:PR_DIFF_MAX_CHARS] + "\n\n... [diff truncated]"
    )

    # Step 4: Build per-agent user messages with pre-read file content
    structural_msg = _build_structural_user_message(
        diff_preview,
        file_contents,
        architecture_mermaid or "",
        repo_full_name,
        pr_number,
        base_branch,
    )
    threat_impact_msg = _build_threat_impact_user_message(
        diff_preview,
        file_contents,
        baseline_findings,
        repo_full_name,
        pr_number,
        base_branch,
    )
    runtime_config_msg = _build_runtime_config_user_message(
        diff_preview,
        file_contents,
        repo_full_name,
        pr_number,
        base_branch,
    )
    severity_reeval_msg = _build_severity_reevaluation_user_message(
        diff_preview,
        file_contents,
        baseline_findings,
        repo_full_name,
        pr_number,
        base_branch,
    )

    # Step 5: Dispatch all 4 sub-agents in parallel
    results = await asyncio.gather(
        _run_single_pr_agent(
            "diff_structural_impact",
            structural_msg,
            agent_specs["diff_structural_impact"].prompt,
            project_id,
            project_dir,
            model_alias=agent_specs["diff_structural_impact"].model_alias,
        ),
        _run_single_pr_agent(
            "threat_impact_analysis",
            threat_impact_msg,
            agent_specs["threat_impact_analysis"].prompt,
            project_id,
            project_dir,
            model_alias=agent_specs["threat_impact_analysis"].model_alias,
        ),
        _run_single_pr_agent(
            "runtime_config_impact",
            runtime_config_msg,
            agent_specs["runtime_config_impact"].prompt,
            project_id,
            project_dir,
            model_alias=agent_specs["runtime_config_impact"].model_alias,
        ),
        _run_single_pr_agent(
            "severity_reevaluation",
            severity_reeval_msg,
            agent_specs["severity_reevaluation"].prompt,
            project_id,
            project_dir,
            model_alias=agent_specs["severity_reevaluation"].model_alias,
        ),
        return_exceptions=True,
    )

    # Step 6: Aggregate findings in Python
    findings = _aggregate_pr_findings(list(results), baseline_findings)
    logger.info(
        "PR #%s: aggregated %d findings after deduplication/filtering",
        pr_number,
        len(findings),
    )

    # Step 7: Save artifact
    artifact = {
        "metadata": _build_pr_metadata(project_id, pr_number, repo_full_name, base_branch, len(findings)),
        "findings": findings,
    }
    _save_pr_artifact(project_id, artifact, org_id=org_id)

    return _load_saved_pr_analysis_artifact(project_id, org_id=org_id)


# ---------------------------------------------------------------------------
# Public orchestrator class
# ---------------------------------------------------------------------------


class PRAnalysisOrchestratorAgent:
    """
    Orchestrator for PR security analysis.

    Uses direct parallel sub-agent dispatch (no LLM coordinator).
    Target: 3-4 minutes end-to-end.
    """

    async def run(
        self,
        project_id: int,
        pr_diff: str,
        architecture_mermaid: str,
        threat_model: Dict[str, Any],
        validated_threat_model: Dict[str, Any],
        repo_full_name: str,
        pr_number: int,
        base_branch: str,
        project_dir: Optional[str] = None,
        workflow_id: Optional[str] = None,
        org_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute the PR analysis pipeline. Returns the pr_analysis_threat_model.
        Raises if schema validation fails on the result.
        """
        from observability.ai_observability import AIWorkflowTracker

        with AIWorkflowTracker(
            "pr_orchestrator",
            job_id=f"{project_id}/{pr_number}",
            metadata={"project_id": project_id, "pr_number": pr_number},
        ):
            return await self._run_impl(
                project_id=project_id,
                pr_diff=pr_diff,
                architecture_mermaid=architecture_mermaid,
                threat_model=threat_model,
                validated_threat_model=validated_threat_model,
                repo_full_name=repo_full_name,
                pr_number=pr_number,
                base_branch=base_branch,
                project_dir=project_dir,
                org_id=org_id,
            )

    async def _run_impl(
        self,
        project_id: int,
        pr_diff: str,
        architecture_mermaid: str,
        threat_model: Dict[str, Any],
        validated_threat_model: Dict[str, Any],
        repo_full_name: str,
        pr_number: int,
        base_branch: str,
        project_dir: Optional[str] = None,
        org_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        await asyncio.sleep(0)
        if not project_dir:
            from project_analysis.workspace import repos_root

            project_dir = str(repos_root(project_id, org_id=org_id))

        result = await _run_pr_analysis_parallel_async(
            project_id=project_id,
            project_dir=project_dir,
            pr_diff=pr_diff,
            architecture_mermaid=architecture_mermaid,
            threat_model=threat_model,
            validated_threat_model=validated_threat_model,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            base_branch=base_branch,
            org_id=org_id,
        )

        if result is None:
            raise RuntimeError("PR analysis did not produce a threat model. Check agent logs.")

        try:
            from jsonschema import Draft202012Validator

            validator = Draft202012Validator(PR_THREAT_MODEL_FILE_SCHEMA)
            errors = sorted(validator.iter_errors(result), key=lambda e: list(e.path))
            if errors:
                first = errors[0]
                path = ".".join(str(p) for p in first.path) if first.path else "$"
                raise ValueError(f"PR threat model validation failed at '{path}': {first.message}")
        except Exception as e:
            logger.warning("PR analysis output schema validation failed: %s", e)
            raise

        return result
