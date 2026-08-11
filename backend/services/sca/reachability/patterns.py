"""Helpers for static reachability candidate-name building."""

from __future__ import annotations

from typing import Iterable

_IGNORED_SEGMENTS: frozenset[str] = frozenset(
    {
        "node_modules",
        ".venv",
        "venv",
        ".tox",
        "dist",
        "build",
        ".git",
        "__pycache__",
    }
)

_LOCKFILE_BASENAMES: frozenset[str] = frozenset(
    {
        "package-lock.json",
        "poetry.lock",
        "Pipfile.lock",
        "yarn.lock",
        "pnpm-lock.yaml",
        "npm-shrinkwrap.json",
    }
)

_JS_EXTENSIONS: frozenset[str] = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"})
_PY_EXTENSIONS: frozenset[str] = frozenset({".py"})
_CONFIG_BASENAMES: frozenset[str] = frozenset({"package.json", "pyproject.toml", "requirements.txt"})


def is_path_ignored(path: str) -> bool:
    normalized = (path or "").replace("\\", "/")
    parts = normalized.split("/")
    if any(segment in _IGNORED_SEGMENTS for segment in parts):
        return True
    if normalized.endswith(".min.js"):
        return True
    last = parts[-1] if parts else ""
    if last in _LOCKFILE_BASENAMES:
        return True
    return False


def file_kind(path: str) -> str | None:
    normalized = (path or "").replace("\\", "/")
    parts = normalized.split("/")
    last = parts[-1] if parts else ""
    if last in _CONFIG_BASENAMES:
        return "config"
    lower_last = last.lower()
    for ext in _JS_EXTENSIONS:
        if lower_last.endswith(ext):
            return "javascript"
    for ext in _PY_EXTENSIONS:
        if lower_last.endswith(ext):
            return "python"
    return None


def npm_candidate_names(name: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    base = (name or "").strip()
    if not base:
        return out
    for candidate in (base, base.lower()):
        if candidate and candidate not in seen:
            seen.add(candidate)
            out.append(candidate)
    if base.startswith("@") and "/" in base:
        scope, _, rest = base.partition("/")
        first_segment = rest.split("/", 1)[0]
        for extra in (scope, first_segment):
            if extra and extra not in seen:
                seen.add(extra)
                out.append(extra)
    return out


def pypi_candidate_names(name: str) -> list[str]:
    base = (name or "").strip().lower()
    if not base:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for candidate in (
        base,
        base.replace("-", "_"),
        base.replace("_", "-"),
        base.replace("-", "."),
        base.replace("_", "."),
    ):
        if candidate and candidate not in seen:
            seen.add(candidate)
            out.append(candidate)
    return out


def candidate_names(ecosystem: str, name: str) -> list[str]:
    if ecosystem == "npm":
        return npm_candidate_names(name)
    if ecosystem == "pypi":
        return pypi_candidate_names(name)
    return []


def excerpt(line: str, *, max_length: int = 500) -> str:
    cleaned = (line or "").rstrip("\r\n")
    return cleaned[:max_length]


def all_finding_candidates(items: Iterable[tuple[str, str]]) -> dict[str, set[str]]:
    """Return a map of candidate token -> set of finding keys that match it."""
    out: dict[str, set[str]] = {}
    for finding_key_str, ecosystem_and_name in items:
        ecosystem, _, name = ecosystem_and_name.partition(":")
        for candidate in candidate_names(ecosystem, name):
            out.setdefault(candidate, set()).add(finding_key_str)
    return out
