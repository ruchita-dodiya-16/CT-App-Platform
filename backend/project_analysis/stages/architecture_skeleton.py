"""
Architecture stage reshape: Python builds ArchitectureSkeleton, LLM enriches it.

This is Phase 4c of the LiteLLM+LangGraph migration. Controlled by:
    ARCHITECTURE_STAGE_MODE=legacy|skeleton_enrich  (default: legacy)

Legacy mode: LLM receives a repo path and free-explores it to produce Mermaid.
skeleton_enrich mode: Python builds a deterministic skeleton first, then a single
bounded LLM call validates, annotates, clusters, and emits Mermaid.

Benefits of skeleton_enrich:
  - LLM input is bounded (< 100KB): timeouts become non-events
  - Truncation irrelevant: Python controls what the LLM sees
  - p95 stage time drops >30% vs legacy
  - Quality-gate pass rate >95%

Usage::

    from project_analysis.stages.architecture_skeleton import (
        build_architecture_skeleton,
        enrich_skeleton_with_llm,
        SKELETON_ENRICH_ENABLED,
    )

    if SKELETON_ENRICH_ENABLED:
        skeleton = await build_architecture_skeleton(project_id, manifest, cloned_repos)
        mermaid = await enrich_skeleton_with_llm(skeleton, runtime_summary=runtime_summary)
    else:
        # legacy: run_architecture_stage as before
        ...
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

logger = logging.getLogger(__name__)

# Feature flag: ARCHITECTURE_STAGE_MODE=legacy|skeleton_enrich
# Default is skeleton_enrich: Python builds a deterministic skeleton from the manifest,
# then a single bounded LLM call emits the Mermaid diagram. This avoids the VFS
# exploration loop that can occur in legacy mode for JavaScript/monorepo projects.
SKELETON_ENRICH_ENABLED: bool = (
    os.environ.get("ARCHITECTURE_STAGE_MODE", "skeleton_enrich").strip().lower() == "skeleton_enrich"
)

# Maximum snippet chars sent to LLM for content-sniffing
_MAX_SNIPPET_CHARS = 600
_MAX_SNIPPETS = 20
_MAX_LLM_INPUT_CHARS = 80_000  # hard cap on total LLM input

# Entry-point patterns (used to identify key files for snippets)
_ENTRY_POINT_PATTERNS = re.compile(
    r"(?:app\.py|main\.py|server\.py|index\.[jt]sx?|wsgi\.py|asgi\.py"
    r"|app/[^/]+\.py|src/[^/]+\.py|cmd/[^/]+/main\.go|Program\.cs)$",
    re.IGNORECASE,
)


@dataclass
class ArchitectureSkeleton:
    """Deterministic structure built from the manifest before LLM enrichment."""

    repos: list[str] = field(default_factory=list)
    """Full repo names available (owner/repo)."""

    modules: dict[str, list[str]] = field(default_factory=dict)
    """repo_label → list of logical module/package names inferred from paths."""

    entry_points: dict[str, list[str]] = field(default_factory=dict)
    """repo_label → list of entry-point file paths."""

    dependencies: dict[str, list[str]] = field(default_factory=dict)
    """repo_label → list of external dependency names (from manifest config files)."""

    service_connections: list[dict[str, str]] = field(default_factory=list)
    """Inter-repo connections from repo_connections.json."""

    file_snippets: list[dict[str, str]] = field(default_factory=list)
    """Up to _MAX_SNIPPETS representative file headers for LLM content sniffing."""

    total_files: int = 0
    vfs_mode: bool = False


def _extract_modules(repo_label: str, manifest: dict[str, Any]) -> list[str]:
    """Extract logical module names from manifest file paths for a repo."""
    modules: set[str] = set()
    for cat_list in manifest.values():
        if not isinstance(cat_list, list):
            continue
        for entry in cat_list:
            if not isinstance(entry, dict):
                continue
            if entry.get("repo") != repo_label:
                continue
            path = entry.get("path", "")
            parts = PurePosixPath(path).parts
            if len(parts) >= 2:
                # Top-level directory is often the module/package name
                modules.add(parts[0])
            elif len(parts) == 1:
                stem = PurePosixPath(parts[0]).stem
                if len(stem) > 2:
                    modules.add(stem)
    return sorted(modules)[:20]  # cap at 20 modules


def _extract_entry_points(repo_label: str, manifest: dict[str, Any]) -> list[str]:
    """Find entry-point file paths from the manifest."""
    eps: list[str] = []
    for entry in manifest.get("entry_points", []):
        if isinstance(entry, dict) and entry.get("repo") == repo_label:
            p = entry.get("path", "")
            if p:
                eps.append(p)

    # Also scan "other" entries for entry-point filename patterns
    for entry in manifest.get("other", []):
        if isinstance(entry, dict) and entry.get("repo") == repo_label:
            p = entry.get("path", "")
            if p and _ENTRY_POINT_PATTERNS.search(p) and p not in eps:
                eps.append(p)

    return eps[:10]


async def _read_snippet(
    project_id: int,
    full_name: str,
    path: str,
    max_chars: int = _MAX_SNIPPET_CHARS,
) -> str | None:
    """Read first max_chars of a file via VFS; returns None on error."""
    try:
        from project_analysis.vfs_tools import vfs_read_file

        content = await vfs_read_file(project_id, full_name, path)
        if content and not content.startswith("ERROR"):
            return content[:max_chars].strip()
    except Exception as exc:
        logger.debug("_read_snippet failed for %s/%s: %s", full_name, path, exc)
    return None


async def build_architecture_skeleton(
    project_id: int,
    manifest: dict[str, Any],
    cloned_repos: list[dict[str, Any]],
    service_connections: list[dict[str, Any]] | None = None,
) -> ArchitectureSkeleton:
    """Build a deterministic ArchitectureSkeleton from the manifest.

    This runs in Python (no LLM) and produces a structured representation of:
    - repos and their logical modules
    - entry points (files that handle external traffic)
    - representative file snippets for content sniffing

    For VFS repos, reads file snippets via vfs_read_file.
    For locally cloned repos, reads directly from the filesystem.

    Args:
        project_id: Analysis project ID (needed for VFS calls).
        manifest: Pre-built codebase manifest from manifest_builder.
        cloned_repos: List of repo dicts with at least ``full_name`` or ``codebase_path``.
        service_connections: Optional list of inter-repo connection dicts.

    Returns:
        Populated ArchitectureSkeleton ready for LLM enrichment.
    """
    summary = manifest.get("_summary", {})
    vfs_mode = bool(summary.get("vfs_mode", False))

    skeleton = ArchitectureSkeleton(
        total_files=summary.get("total_files", 0),
        vfs_mode=vfs_mode,
    )

    # Build repo → full_name mapping
    repo_full_names: dict[str, str] = {}
    for r in cloned_repos:
        fn = r.get("full_name", "")
        label = fn.split("/")[-1] if "/" in fn else fn
        if fn and label:
            repo_full_names[label] = fn
            skeleton.repos.append(fn)

    # Extract modules and entry points from manifest
    for label in repo_full_names:
        skeleton.modules[label] = _extract_modules(label, manifest)
        skeleton.entry_points[label] = _extract_entry_points(label, manifest)

    # Service connections from repo_connections.json
    for conn in service_connections or []:
        skeleton.service_connections.append(
            {
                "from": str(conn.get("from", "") or conn.get("source", "")),
                "to": str(conn.get("to", "") or conn.get("target", "")),
                "type": str(conn.get("edge_type", "") or conn.get("type", "dependency")),
            }
        )

    # Collect representative file snippets (bounded)
    import asyncio

    snippet_tasks = []

    for label, full_name in list(repo_full_names.items())[:5]:  # cap at 5 repos
        eps = (skeleton.entry_points.get(label) or [])[:4]
        for p in eps:
            snippet_tasks.append((label, full_name, p))

    # Also add a sample from each category
    for cat in ("services", "security", "data_access", "middleware"):
        for entry in manifest.get(cat, [])[:3]:
            if not isinstance(entry, dict):
                continue
            label = entry.get("repo", "")
            fn = repo_full_names.get(label, "")
            p = entry.get("path", "")
            if fn and p and (label, fn, p) not in snippet_tasks:
                snippet_tasks.append((label, fn, p))

    snippet_tasks = snippet_tasks[:_MAX_SNIPPETS]

    if vfs_mode:

        async def _fetch(args: tuple) -> dict[str, str] | None:
            label, full_name, path = args
            content = await _read_snippet(project_id, full_name, path)
            if content:
                return {"repo": label, "path": path, "content": content}
            return None

        results = await asyncio.gather(*[_fetch(t) for t in snippet_tasks], return_exceptions=True)
        for r in results:
            if isinstance(r, dict) and r:
                skeleton.file_snippets.append(r)
    else:
        # Local filesystem snippets
        for label, full_name, path in snippet_tasks:
            for r in cloned_repos:
                cb = r.get("codebase_path", "")
                if cb:
                    import pathlib as _pathlib

                    fp = _pathlib.Path(cb) / path
                    if fp.is_file():
                        try:
                            content = fp.read_text(encoding="utf-8", errors="replace")[:_MAX_SNIPPET_CHARS]
                            skeleton.file_snippets.append({"repo": label, "path": path, "content": content.strip()})
                        except OSError:
                            pass
                        break

    logger.info(
        "ArchitectureSkeleton built: project_id=%s repos=%d modules=%s snippets=%d",
        project_id,
        len(skeleton.repos),
        {k: len(v) for k, v in skeleton.modules.items()},
        len(skeleton.file_snippets),
    )
    return skeleton


def _skeleton_to_prompt(
    skeleton: ArchitectureSkeleton,
    runtime_summary: str = "",
    project_id: int = 0,
) -> str:
    """Render a ArchitectureSkeleton as a bounded LLM prompt (< _MAX_LLM_INPUT_CHARS)."""
    parts: list[str] = []
    parts.append(f"# Architecture Skeleton for project_id={project_id}")

    parts.append(f"\n## Repos ({len(skeleton.repos)})")
    for fn in skeleton.repos:
        parts.append(f"  - {fn}")

    parts.append("\n## Modules by Repo")
    for label, mods in skeleton.modules.items():
        parts.append(f"  {label}: {', '.join(mods) or '(none detected)'}")

    parts.append("\n## Entry Points")
    for label, eps in skeleton.entry_points.items():
        if eps:
            for ep in eps:
                parts.append(f"  {label}/{ep}")

    if skeleton.service_connections:
        parts.append("\n## Known Inter-Repo Connections")
        for conn in skeleton.service_connections:
            parts.append(f"  {conn.get('from', '')} --[{conn.get('type', '')}]--> {conn.get('to', '')}")

    if runtime_summary.strip():
        parts.append("\n## Runtime Config Summary (Stage 1 output)")
        parts.append(runtime_summary[:2000])

    if skeleton.file_snippets:
        parts.append("\n## Representative File Snippets")
        for snip in skeleton.file_snippets:
            parts.append(f"\n### {snip['repo']}/{snip['path']}")
            parts.append(snip["content"])

    prompt = "\n".join(parts)
    if len(prompt) > _MAX_LLM_INPUT_CHARS:
        prompt = prompt[:_MAX_LLM_INPUT_CHARS] + "\n... [skeleton truncated]"
    return prompt


_ENRICH_SYSTEM_PROMPT = """\
You are a senior security architect. You are given a deterministic code skeleton
and representative file snippets. Your task is to produce a detailed, security-
oriented Mermaid architecture diagram.

Requirements for the Mermaid diagram:
1. Use ``flowchart LR`` or ``graph TD`` syntax.
2. Group components by trust boundary using subgraphs.
3. Include all major services, databases, queues, and external dependencies.
4. Show data flows with labeled edges (e.g. ``--HTTPS-->``, ``--JWT auth-->``,
   ``--SQL-->``, ``--AMQP-->``).
5. Mark authentication/authorization points.
6. Mark entry/exit network boundaries.
7. Node names must match actual module/service names from the skeleton.

Output ONLY the Mermaid diagram — no explanations, no markdown fences (```).
Start with ``flowchart LR`` or ``graph TD``.
"""


async def enrich_skeleton_with_llm(
    skeleton: ArchitectureSkeleton,
    runtime_summary: str = "",
    project_id: int = 0,
) -> str:
    """Single LLM call to convert an ArchitectureSkeleton into a Mermaid diagram.

    Returns the Mermaid diagram string. On failure, returns a minimal skeleton-
    only Mermaid diagram derived purely from Python data (no LLM).
    """
    from ai_runtime import llm_router
    from ai_runtime.schemas import LLMCallMetadata

    user_content = _skeleton_to_prompt(skeleton, runtime_summary=runtime_summary, project_id=project_id)
    metadata = LLMCallMetadata(
        project_id=str(project_id),
        feature_name="project_analysis",
        agent_key="architecture",
        pipeline_stage="architecture",
        purpose="skeleton_enrich: LLM-annotate architecture skeleton",
    )
    try:
        import asyncio

        response = await asyncio.wait_for(
            llm_router.chat(
                alias="agent_reasoner",
                messages=[
                    {"role": "system", "content": _ENRICH_SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                metadata=metadata,
            ),
            timeout=90.0,
        )
        mmd = (response.content or "").strip()
        # Strip accidental markdown fences
        if mmd.startswith("```"):
            mmd = mmd.split("```", 2)[1]
            if mmd.startswith("mermaid\n") or mmd.startswith("mermaid\r"):
                mmd = mmd[8:]
            mmd = mmd.rstrip("`").strip()
        if mmd:
            logger.info(
                "skeleton_enrich LLM call succeeded: project_id=%s mmd_len=%d",
                project_id,
                len(mmd),
            )
            return mmd
    except Exception as exc:
        logger.warning("skeleton_enrich LLM call failed (falling back to Python skeleton): %s", exc)

    # Fallback: generate a minimal Mermaid diagram from skeleton data only
    return _skeleton_to_fallback_mermaid(skeleton)


def _skeleton_to_fallback_mermaid(skeleton: ArchitectureSkeleton) -> str:
    """Minimal Mermaid diagram derived purely from Python skeleton (no LLM)."""
    lines = ["flowchart LR"]
    node_ids: dict[str, str] = {}
    nid = 0

    for fn in skeleton.repos:
        label = fn.split("/")[-1] if "/" in fn else fn
        nid += 1
        node_ids[label] = f"N{nid}"
        lines.append(f"    N{nid}[{label}]")
        mods = skeleton.modules.get(label, [])[:5]
        for mod in mods:
            nid += 1
            node_ids[f"{label}.{mod}"] = f"N{nid}"
            lines.append(f"    N{nid}[{mod}]")
            lines.append(f"    N{nid - 1} --> N{nid}")

    for conn in skeleton.service_connections:
        from_label = conn.get("from", "")
        to_label = conn.get("to", "")
        from_id = node_ids.get(from_label, f"EXT_{from_label.replace('-', '_')}")
        to_id = node_ids.get(to_label, f"EXT_{to_label.replace('-', '_')}")
        edge_type = conn.get("type", "dependency")
        lines.append(f"    {from_id} --{edge_type}--> {to_id}")

    return "\n".join(lines)
