"""Policy and helpers for bounded VFS grep (zero-clone repo search).

Prevents whole-repo GitHub API scans by applying default runtime/config file
globs, file and match caps, concurrency limits, and cooperative stage deadlines.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Tuple

# Default globs when the agent omits file_glob (runtime / deployment config only).
DEFAULT_RUNTIME_GREP_GLOBS: Tuple[str, ...] = (
    "Dockerfile",
    "Dockerfile.*",
    "**/Dockerfile",
    "**/Dockerfile.*",
    "docker-compose*.yml",
    "docker-compose*.yaml",
    "**/docker-compose*.yml",
    "**/docker-compose*.yaml",
    "compose*.yml",
    "compose*.yaml",
    "**/compose*.yml",
    "**/compose*.yaml",
    "**/*.env",
    "**/*.env.*",
    "**/.env",
    "**/.env.*",
    "**/Jenkinsfile",
    "**/Jenkinsfile.*",
    "**/.github/**/*.yml",
    "**/.github/**/*.yaml",
    "**/k8s/**/*.yml",
    "**/k8s/**/*.yaml",
    "**/kubernetes/**/*.yml",
    "**/kubernetes/**/*.yaml",
    "**/helm/**/*.yml",
    "**/helm/**/*.yaml",
    "**/Chart.yaml",
    "**/values*.yaml",
    "**/values*.yml",
    "**/*.tf",
    "**/*.tfvars",
    "**/application*.yml",
    "**/application*.yaml",
    "**/application*.properties",
    "**/*.toml",
    "**/config/**/*.yml",
    "**/config/**/*.yaml",
    "**/config/**/*.json",
)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
        return value if value > 0 else default
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
        return value if value > 0 else default
    except ValueError:
        return default


MAX_GREP_FILES = _env_int("VFS_GREP_MAX_FILES", 50)
MAX_GREP_MATCHES = _env_int("VFS_GREP_MAX_MATCHES", 150)
MAX_GREP_CONCURRENT = _env_int("VFS_GREP_MAX_CONCURRENT", 8)
GREP_DEADLINE_RESERVE_SECONDS = _env_float("VFS_GREP_DEADLINE_RESERVE_SECONDS", 3.0)


@dataclass(frozen=True)
class GrepFilesResult:
    """Structured grep outcome for tools and logging."""

    matches: List[dict]
    scanned_files: int
    candidate_files: int
    truncated_files: bool
    truncated_matches: bool
    applied_file_globs: Tuple[str, ...]
    deadline_exceeded: bool

    def format_footer(self) -> str:
        """Human-readable summary for agent tool output."""
        parts: List[str] = []
        if self.applied_file_globs:
            globs = ", ".join(self.applied_file_globs[:6])
            if len(self.applied_file_globs) > 6:
                globs += f", ... (+{len(self.applied_file_globs) - 6} more)"
            parts.append(f"file_globs={globs}")
        parts.append(f"scanned={self.scanned_files}/{self.candidate_files}")
        if self.truncated_files:
            parts.append(f"truncated_files (cap={MAX_GREP_FILES})")
        if self.truncated_matches:
            parts.append(f"truncated_matches (cap={MAX_GREP_MATCHES})")
        if self.deadline_exceeded:
            parts.append("stopped_early (stage deadline)")
        if not parts:
            return ""
        return "\n# vfs_grep: " + "; ".join(parts)


def _path_priority(path: str) -> int:
    """Lower value = scan earlier (Docker/compose/env before generic source)."""
    lower = path.lower()
    base = lower.rsplit("/", 1)[-1]
    if base == "dockerfile" or base.startswith("dockerfile."):
        return 0
    if "docker-compose" in lower or base.startswith("compose."):
        return 1
    if ".env" in base or base == ".env":
        return 2
    if lower.endswith((".yml", ".yaml")):
        return 3
    if "jenkinsfile" in lower:
        return 4
    if lower.endswith((".tf", ".tfvars", ".properties", ".toml")):
        return 5
    if "/.github/" in lower:
        return 6
    return 50


def _matches_any_glob(path: str, globs: Sequence[str]) -> bool:
    return any(fnmatch.fnmatch(path, g) for g in globs)


def resolve_grep_candidate_paths(
    blob_paths: Iterable[str],
    *,
    file_glob: Optional[str],
) -> Tuple[List[str], Tuple[str, ...], int, bool]:
    """Filter and prioritize paths to scan.

    Returns:
        (paths_to_scan, applied_globs, total_candidates, truncated_files)
        where *paths_to_scan* has at most MAX_GREP_FILES entries.
    """
    paths = list(blob_paths)
    if file_glob:
        applied = (file_glob,)
        filtered = [p for p in paths if fnmatch.fnmatch(p, file_glob)]
    else:
        applied = DEFAULT_RUNTIME_GREP_GLOBS
        filtered = [p for p in paths if _matches_any_glob(p, applied)]

    filtered.sort(key=lambda p: (_path_priority(p), p))
    candidate_count = len(filtered)
    truncated = candidate_count > MAX_GREP_FILES
    if truncated:
        filtered = filtered[:MAX_GREP_FILES]
    return filtered, applied, candidate_count, truncated


def effective_grep_deadline(deadline_monotonic: Optional[float]) -> Optional[float]:
    """Return monotonic deadline for grep work (reserve time for LLM/tool return)."""
    if deadline_monotonic is None:
        return None
    return deadline_monotonic - GREP_DEADLINE_RESERVE_SECONDS


def compile_grep_pattern(pattern: str) -> re.Pattern[str]:
    """Compile regex; raises re.error on invalid patterns."""
    return re.compile(pattern)


def format_grep_tool_output(result: GrepFilesResult) -> str:
    """Format matches plus optional policy footer for LLM consumption."""
    lines = [f"{m['path']}:{m['line']}: {m['content']}" for m in result.matches]
    footer = result.format_footer()
    if footer:
        lines.append(footer)
    return "\n".join(lines)
