"""
Pure-Python codebase manifest builder.

Replaces the LLM's Phase 1 (Glob/Grep-based enumeration) which takes 5-8 minutes.
This runs in < 3 seconds using pathlib.Path.rglob and is called from the pipeline
before Stage 3 (Threat Modeler) starts. The result is injected into the Threat
Modeler's user message so it can skip Phase 1 entirely.

``build_manifest`` operates on locally cloned repos (codebase_path present).
``build_vfs_manifest`` operates on zero-clone VFS repos via VCSContentService.
``build_semantic_manifest`` enhances the path-based manifest with a single ~30-second
Haiku LLM call that re-categorizes files in the ``other`` bucket by reading their
first 25 lines (imports, class/function declarations). Falls back silently to the
pure path-based result if the LLM call fails or times out.
"""

from __future__ import annotations

import asyncio
import json
import logging
import pathlib
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

_GLOBS: Dict[str, List[str]] = {
    "entry_points": [
        "**/routes/**",
        "**/routes.ts",
        "**/routes.tsx",
        "**/routes.js",
        "**/controllers/**",
        "**/views/**",
        "**/api/**",
        "**/handlers/**",
        "**/webhooks/**",
        "**/webhooks.ts",
        "**/server/index.ts",
        "**/server/index.js",
    ],
    "middleware": [
        "**/middleware/**",
        "**/interceptors/**",
        "**/guards/**",
        "**/decorators/**",
        "**/core/middleware.ts",
        "**/core/middleware.js",
    ],
    "data_access": [
        "**/models/**",
        "**/repositories/**",
        "**/db/**",
        "**/migrations/**",
        "**/queries/**",
    ],
    "config": [
        "**/*.env*",
        "**/docker-compose*",
        "**/Dockerfile*",
        "**/*.yaml",
        "**/*.yml",
        "**/*.toml",
        "**/*.tf",
        "**/package.json",
        "**/package-lock.json",
        "**/yarn.lock",
        "**/pnpm-lock.yaml",
    ],
    "services": [
        "**/services/**",
        "**/domain/**",
        "**/utils/**",
        "**/helpers/**",
        "**/lib/**",
    ],
    "security": [
        "**/auth/**",
        "**/crypto/**",
        "**/tokens/**",
        "**/secrets/**",
        "**/permissions/**",
        "**/core/auth.ts",
        "**/core/auth.js",
    ],
    "external": [
        "**/clients/**",
        "**/integrations/**",
        "**/adapters/**",
        "**/producers/**",
        "**/consumers/**",
    ],
}

_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".go",
        ".java",
        ".rb",
        ".rs",
        ".cs",
        ".php",
        ".yaml",
        ".yml",
        ".toml",
        ".tf",
        ".env",
    }
)

_SKIP_DIRS: frozenset[str] = frozenset(
    {
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        ".git",
        "dist",
        "build",
        ".next",
        ".mypy_cache",
        ".pytest_cache",
        "coverage",
        ".tox",
        "htmlcov",
    }
)


def build_manifest(repo_paths: List[str]) -> Dict:
    """Enumerate all source files across repos in < 3 seconds.

    Returns a structured manifest dict categorised by architectural role.
    The manifest is JSON-serialisable and safe to embed in a prompt.

    Args:
        repo_paths: List of absolute paths to cloned repository roots.

    Returns:
        Dict with keys: entry_points, middleware, data_access, config,
        services, security, external, other, _summary.
    """
    manifest: Dict[str, list] = {cat: [] for cat in _GLOBS}
    manifest["other"] = []

    for repo_path_str in repo_paths:
        root = pathlib.Path(repo_path_str)
        if not root.exists():
            continue

        repo_name = root.name

        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix not in _EXTENSIONS:
                continue
            # Skip any path component that is a known skip directory
            if any(part in _SKIP_DIRS for part in path.parts):
                continue

            try:
                rel = str(path.relative_to(root))
            except ValueError:
                rel = str(path)

            entry = {
                "repo": repo_name,
                "path": rel,
                "abs": str(path),
            }

            categorized = False
            for cat, patterns in _GLOBS.items():
                if any(path.match(p) for p in patterns):
                    manifest[cat].append(entry)
                    categorized = True
                    break

            if not categorized:
                manifest["other"].append(entry)

    total = sum(len(v) for v in manifest.values())
    manifest["_summary"] = {
        "total_files": total,
        "repos": [pathlib.Path(p).name for p in repo_paths],
        "by_category": {cat: len(manifest[cat]) for cat in list(_GLOBS.keys()) + ["other"]},
    }

    return manifest


async def build_vfs_manifest(project_id: int, cloned_repos: List[Dict]) -> Dict:
    """Build a codebase manifest using VFS (zero-clone) repo access.

    Called when repos have no ``codebase_path`` (zero-clone mode). Enumerates
    files via ``vfs_glob`` using the registered VFS context for the project.

    Returns the same dict shape as ``build_manifest()``.

    Args:
        project_id: Project ID; must have an active VFS context registered.
        cloned_repos: List of repo dicts (must have ``full_name``).

    Returns:
        Manifest dict with same structure as ``build_manifest()``.
        Falls back to empty manifest on any VFS error (logs warning).
    """
    from project_analysis.vfs_tools import vfs_glob

    manifest: Dict[str, list] = {cat: [] for cat in _GLOBS}
    manifest["other"] = []
    repo_names: List[str] = []

    for repo_spec in cloned_repos:
        full_name = repo_spec.get("full_name", "")
        if not full_name:
            continue
        repo_names.append(full_name)
        repo_label = full_name.split("/")[-1] if "/" in full_name else full_name

        # Enumerate all files matching known source extensions via a broad glob
        all_paths: List[str] = []
        for ext in (
            ".py",
            ".ts",
            ".tsx",
            ".js",
            ".jsx",
            ".go",
            ".java",
            ".rb",
            ".rs",
            ".cs",
            ".php",
            ".yaml",
            ".yml",
            ".toml",
            ".tf",
            ".env",
        ):
            try:
                raw = await vfs_glob(project_id, full_name, f"**/*{ext}")
                if raw and not raw.startswith("ERROR"):
                    all_paths.extend(p.strip() for p in raw.splitlines() if p.strip())
            except Exception as exc:
                logger.debug("vfs_glob failed for %s %s: %s", full_name, ext, exc)

        # Dependency lockfiles / package manifests (no extension in _EXTENSIONS loop above)
        for lock_pattern in (
            "**/package.json",
            "**/package-lock.json",
            "**/yarn.lock",
            "**/pnpm-lock.yaml",
        ):
            try:
                raw = await vfs_glob(project_id, full_name, lock_pattern)
                if raw and not raw.startswith("ERROR"):
                    all_paths.extend(p.strip() for p in raw.splitlines() if p.strip())
            except Exception as exc:
                logger.debug("vfs_glob failed for %s %s: %s", full_name, lock_pattern, exc)

        # Also add env-style files that don't have extensions matched above
        for env_pattern in ("**/.env*", "**/docker-compose*", "**/Dockerfile*"):
            try:
                raw = await vfs_glob(project_id, full_name, env_pattern)
                if raw and not raw.startswith("ERROR"):
                    all_paths.extend(p.strip() for p in raw.splitlines() if p.strip())
            except Exception as exc:
                logger.debug("vfs_glob failed for %s %s: %s", full_name, env_pattern, exc)

        # Deduplicate while preserving order
        seen: set = set()
        unique_paths: List[str] = []
        for p in all_paths:
            if p not in seen:
                seen.add(p)
                unique_paths.append(p)

        for rel in unique_paths:
            # Skip known noise dirs (check path components)
            parts = rel.replace("\\", "/").split("/")
            if any(part in _SKIP_DIRS for part in parts):
                continue

            entry = {
                "repo": repo_label,
                "full_name": full_name,
                "path": rel,
                # No "abs" in VFS mode — agents use vfs_read_file instead
            }

            p_obj = pathlib.PurePosixPath(rel)
            categorized = False
            for cat, patterns in _GLOBS.items():
                if any(p_obj.match(pat) for pat in patterns):
                    manifest[cat].append(entry)
                    categorized = True
                    break
            if not categorized:
                manifest["other"].append(entry)

    total = sum(len(v) for k, v in manifest.items() if k != "_summary")
    manifest["_summary"] = {
        "total_files": total,
        "repos": repo_names,
        "vfs_mode": True,
        "by_category": {cat: len(manifest[cat]) for cat in list(_GLOBS.keys()) + ["other"]},
    }
    logger.info(
        "VFS manifest built: project_id=%s repos=%s total_files=%s",
        project_id,
        repo_names,
        total,
    )
    return manifest


def manifest_to_prompt_text(manifest: Dict, max_chars: int = 40_000) -> str:
    """Render the manifest as a compact text block suitable for embedding in an LLM prompt.

    Caps output at max_chars to avoid exceeding context window budgets.
    """
    import json

    raw = json.dumps(manifest, indent=2)
    if len(raw) <= max_chars:
        return raw

    # Truncate non-summary sections to fit within budget.
    # Always keep _summary intact; trim file lists from largest category first.
    summary = manifest.get("_summary", {})
    categories = [c for c in manifest if c != "_summary"]
    # Sort by number of entries descending so we trim the most from biggest categories
    categories.sort(key=lambda c: len(manifest[c]), reverse=True)

    trimmed = {c: list(manifest[c]) for c in categories}
    trimmed["_summary"] = summary

    for cat in categories:
        raw = json.dumps(trimmed, indent=2)
        if len(raw) <= max_chars:
            break
        # Drop half the entries from this category
        half = max(1, len(trimmed[cat]) // 2)
        kept = trimmed[cat][:half]
        original_count = len(manifest[cat])
        trimmed[cat] = kept
        trimmed["_summary"] = {
            **summary,
            f"_truncated_{cat}": f"showing {len(kept)}/{original_count}",
        }

    raw = json.dumps(trimmed, indent=2)
    if len(raw) > max_chars:
        raw = raw[:max_chars] + "\n... [manifest truncated to fit context budget]"
    return raw


# ---------------------------------------------------------------------------
# Semantic manifest — LLM-assisted content-based categorization
# ---------------------------------------------------------------------------

_SEMANTIC_CATEGORIES = (
    "entry_point",
    "middleware",
    "data_access",
    "config",
    "service",
    "security",
    "external",
    "test",
    "static",
    "other",
)

_SEMANTIC_SYSTEM_PROMPT = (
    "You are a security-focused code analyst. "
    "Categorize each source file below by its security-relevant architectural role. "
    "Return ONLY a JSON object mapping each file path (exactly as given) to one of these categories: "
    + ", ".join(_SEMANTIC_CATEGORIES)
    + ". "
    "Use the imports, class names, and function names shown to determine the role. "
    "Do not add commentary — return only the JSON object."
)

_HEADER_LINES = 25  # lines to read per file for content sniffing
_BATCH_SIZE = 50  # files per LLM call
_LLM_TIMEOUT = 30.0  # seconds; we'd rather fall back than stall the pipeline


def _read_file_header(abs_path: str) -> Optional[str]:
    """Read the first _HEADER_LINES lines of a file, ignoring read errors."""
    try:
        with open(abs_path, "r", encoding="utf-8", errors="replace") as fh:
            lines = []
            for i, line in enumerate(fh):
                if i >= _HEADER_LINES:
                    break
                lines.append(line)
        return "".join(lines).strip()
    except OSError:
        return None


async def _classify_batch(entries: List[Dict], loop: asyncio.AbstractEventLoop) -> Dict[str, str]:
    """Send one batch of file headers to Haiku; return path → category mapping."""
    from ai_runtime import llm_router
    from ai_runtime.schemas import LLMCallMetadata

    # Build prompt: "path: <header>" blocks, read in executor to avoid blocking
    blocks: List[str] = []
    for entry in entries:
        header = await loop.run_in_executor(None, _read_file_header, entry["abs"])
        if header:
            blocks.append(f"### {entry['path']}\n{header}")

    if not blocks:
        return {}

    user_content = "\n\n".join(blocks)
    metadata = LLMCallMetadata(
        feature_name="project_analysis",
        agent_key="manifest_semantic_classifier",
        pipeline_stage="manifest_build",
        purpose="Categorize uncategorized manifest files by content",
    )
    try:
        response = await asyncio.wait_for(
            llm_router.chat(
                alias="agent_fast",
                messages=[
                    {"role": "system", "content": _SEMANTIC_SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                metadata=metadata,
            ),
            timeout=_LLM_TIMEOUT,
        )
        raw_content = response.content or ""
        # Strip markdown code fences if present
        raw_content = raw_content.strip()
        if raw_content.startswith("```"):
            raw_content = raw_content.split("```", 2)[1]
            if raw_content.startswith("json"):
                raw_content = raw_content[4:]
            raw_content = raw_content.rstrip("`").strip()
        mapping = json.loads(raw_content)
        if isinstance(mapping, dict):
            return {k: str(v) for k, v in mapping.items()}
    except (asyncio.TimeoutError, json.JSONDecodeError, Exception) as exc:
        logger.debug("Semantic manifest batch classification failed (will keep path-based): %s", exc)
    return {}


async def build_semantic_manifest(repo_paths: List[str]) -> Dict:
    """Build a manifest enriched with LLM-based content categorization.

    Runs ``build_manifest()`` (path-based, < 3s) first, then sends files in the
    ``other`` bucket to Haiku in batches of up to ``_BATCH_SIZE`` files.  Each
    batch call reads the first ``_HEADER_LINES`` lines of each file so the LLM
    can classify by imports and class/function names rather than path alone.

    Falls back silently to the pure path-based manifest if any LLM call fails,
    times out, or returns unparseable JSON.

    Returns the same dict shape as ``build_manifest()``.
    """
    manifest = build_manifest(repo_paths)
    other_entries: List[Dict] = manifest.get("other", [])

    if not other_entries:
        logger.debug("Semantic manifest: no 'other' files to classify")
        return manifest

    logger.info(
        "Semantic manifest: classifying %d 'other' files via LLM (batches of %d)",
        len(other_entries),
        _BATCH_SIZE,
    )

    loop = asyncio.get_event_loop()
    batches = [other_entries[i : i + _BATCH_SIZE] for i in range(0, len(other_entries), _BATCH_SIZE)]

    # Run batches concurrently (they're all fast Haiku calls)
    batch_results = await asyncio.gather(
        *[_classify_batch(batch, loop) for batch in batches],
        return_exceptions=True,
    )

    # Merge all batch results; exceptions are treated as empty (fallback)
    path_to_category: Dict[str, str] = {}
    for result in batch_results:
        if isinstance(result, dict):
            path_to_category.update(result)

    if not path_to_category:
        logger.debug("Semantic manifest: LLM returned no classifications, keeping path-based result")
        return manifest

    # Re-distribute entries from 'other' into their LLM-assigned categories
    valid_categories = set(_SEMANTIC_CATEGORIES) - {"other"}
    # Map semantic category names to manifest keys (entry_point → entry_points, etc.)
    _CAT_MAP = {
        "entry_point": "entry_points",
        "middleware": "middleware",
        "data_access": "data_access",
        "config": "config",
        "service": "services",
        "security": "security",
        "external": "external",
        "test": "other",  # keep test files in 'other' so sub-agents see them
        "static": "other",
        "other": "other",
    }

    remaining_other: List[Dict] = []
    reclassified = 0
    for entry in other_entries:
        sem_cat = path_to_category.get(entry["path"])
        if sem_cat and sem_cat in valid_categories and sem_cat not in ("test", "static"):
            manifest_key = _CAT_MAP.get(sem_cat, "other")
            if manifest_key != "other" and manifest_key in manifest:
                manifest[manifest_key].append({**entry, "semantic_category": sem_cat})
                reclassified += 1
                continue
        remaining_other.append(entry)

    manifest["other"] = remaining_other

    # Rebuild summary with updated counts
    summary = manifest.get("_summary", {})
    manifest["_summary"] = {
        **summary,
        "by_category": {cat: len(manifest[cat]) for cat in list(_GLOBS.keys()) + ["other"]},
        "semantic_reclassified": reclassified,
    }
    logger.info(
        "Semantic manifest: reclassified %d/%d 'other' files into specific categories",
        reclassified,
        len(other_entries),
    )
    return manifest
