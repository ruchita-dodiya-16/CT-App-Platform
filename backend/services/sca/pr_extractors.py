from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

import tomllib

from services.sca.models import DependencyRequest
from services.sca.versioning import normalize_name
from shared.diff_utils import added_lines, parse_unified_diff

DEPENDENCY_FILE_BASENAMES: frozenset[str] = frozenset(
    {
        "package.json",
        "package-lock.json",
        "requirements.txt",
        "pyproject.toml",
        "poetry.lock",
        "Pipfile",
        "Pipfile.lock",
    }
)

_SCA_SOURCE_EXTENSIONS: frozenset[str] = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".py"})
_SCA_IGNORED_SEGMENTS: frozenset[str] = frozenset(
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
_SCA_IGNORED_BASENAMES: frozenset[str] = frozenset(
    {
        "yarn.lock",
        "pnpm-lock.yaml",
        "npm-shrinkwrap.json",
    }
)


@dataclass
class ExtractedChanges:
    packages: list[DependencyRequest] = field(default_factory=list)
    changed_files: list[str] = field(default_factory=list)
    parser_warnings: list[str] = field(default_factory=list)
    lockfile_only: bool = False
    had_supported_dependency_file: bool = False


def is_dependency_file_path(path: str) -> bool:
    return PurePosixPath((path or "").replace("\\", "/")).name in DEPENDENCY_FILE_BASENAMES


def _basename(path: str) -> str:
    return PurePosixPath(path.replace("\\", "/")).name


def _dedupe(packages: list[DependencyRequest]) -> list[DependencyRequest]:
    seen: set[tuple[str, str, str | None]] = set()
    result: list[DependencyRequest] = []
    for package in packages:
        key = (package.ecosystem, package.name, package.requested_specifier)
        if key in seen:
            continue
        seen.add(key)
        result.append(package)
        if len(result) >= 200:
            break
    return result


def _dep_group(section: str) -> str:
    section = section.lower()
    if "dev" in section:
        return "dev"
    if "optional" in section:
        return "optional"
    return "runtime"


def _parse_package_json(
    path: str, lines: list[str], content: str | None, warnings: list[str]
) -> list[DependencyRequest]:
    names: set[str] = set()
    for line in lines:
        match = re.search(r'"([^"]+)"\s*:\s*"([^"]+)"', line)
        if match:
            names.add(match.group(1))
    payload: dict[str, Any] = {}
    if content:
        try:
            payload = json.loads(content)
        except Exception:
            warnings.append(f"parser_uncertain:{path}")
    packages: list[DependencyRequest] = []
    sections = ["dependencies", "devDependencies", "optionalDependencies"]
    for section in sections:
        deps = payload.get(section) if payload else {}
        if isinstance(deps, dict):
            for name in sorted(names & set(deps.keys())):
                packages.append(
                    DependencyRequest(
                        ecosystem="npm",
                        name=normalize_name(ecosystem="npm", name=name),
                        requested_specifier=str(deps[name]),
                        dependency_group=_dep_group(section),
                        source_file=path,
                    )
                )
    if not packages:
        for line in lines:
            match = re.search(r'"([^"]+)"\s*:\s*"([^"]+)"', line)
            if match:
                packages.append(
                    DependencyRequest(
                        ecosystem="npm",
                        name=normalize_name(ecosystem="npm", name=match.group(1)),
                        requested_specifier=match.group(2),
                        dependency_group="unknown",
                        source_file=path,
                    )
                )
    return packages


def _parse_requirement_line(line: str, path: str) -> DependencyRequest | None:
    cleaned = line.split("#", 1)[0].strip()
    if not cleaned or cleaned.startswith(("-", "--")):
        return None
    match = re.match(r"([A-Za-z0-9_.-]+)\s*(.*)$", cleaned)
    if not match:
        return None
    name = normalize_name(ecosystem="pypi", name=match.group(1))
    specifier = match.group(2).strip() or None
    return DependencyRequest(
        ecosystem="pypi",
        name=name,
        requested_specifier=specifier,
        resolved_version=specifier[2:] if specifier and specifier.startswith("==") else None,
        dependency_group="runtime",
        source_file=path,
    )


def _parse_requirements(path: str, lines: list[str]) -> list[DependencyRequest]:
    return [package for line in lines if (package := _parse_requirement_line(line, path))]


def _parse_pyproject(path: str, lines: list[str], content: str | None, warnings: list[str]) -> list[DependencyRequest]:
    wanted = {line.strip().strip('",') for line in lines if line.strip()}
    if not content:
        return [
            _parse_requirement_line(line.strip('",'), path)
            for line in wanted
            if _parse_requirement_line(line.strip('",'), path)
        ]
    try:
        payload = tomllib.loads(content)
    except Exception:
        warnings.append(f"parser_uncertain:{path}")
        return []
    collected: list[str] = []
    project = payload.get("project") or {}
    collected.extend(project.get("dependencies") or [])
    poetry = (payload.get("tool") or {}).get("poetry") or {}
    for section_name in ("dependencies", "dev-dependencies"):
        deps = poetry.get(section_name) or {}
        if isinstance(deps, dict):
            for name, specifier in deps.items():
                if name.lower() == "python":
                    continue
                collected.append(f"{name}{specifier if isinstance(specifier, str) else ''}")
    result: list[DependencyRequest] = []
    for entry in collected:
        if wanted and not any(token in entry for token in wanted):
            continue
        package = _parse_requirement_line(entry, path)
        if package is not None:
            result.append(package)
    return result


def _parse_package_lock(path: str, lines: list[str]) -> list[DependencyRequest]:
    packages: list[DependencyRequest] = []
    current_name: str | None = None
    for line in lines:
        name_match = re.search(r'"(?:node_modules/)?([^"/]+)"\s*:', line)
        if name_match:
            current_name = name_match.group(1)
        version_match = re.search(r'"version"\s*:\s*"([^"]+)"', line)
        if current_name and version_match:
            packages.append(
                DependencyRequest(
                    ecosystem="npm",
                    name=normalize_name(ecosystem="npm", name=current_name),
                    requested_specifier=version_match.group(1),
                    resolved_version=version_match.group(1),
                    dependency_group="transitive",
                    source_file=path,
                )
            )
            current_name = None
    return packages


def _parse_poetry_lock(path: str, lines: list[str]) -> list[DependencyRequest]:
    packages: list[DependencyRequest] = []
    current_name: str | None = None
    for line in lines:
        name_match = re.search(r'name\s*=\s*"([^"]+)"', line)
        version_match = re.search(r'version\s*=\s*"([^"]+)"', line)
        if name_match:
            current_name = name_match.group(1)
        elif current_name and version_match:
            packages.append(
                DependencyRequest(
                    ecosystem="pypi",
                    name=normalize_name(ecosystem="pypi", name=current_name),
                    requested_specifier=f"=={version_match.group(1)}",
                    resolved_version=version_match.group(1),
                    dependency_group="transitive",
                    source_file=path,
                )
            )
            current_name = None
    return packages


def _parse_pipfile(path: str, lines: list[str]) -> list[DependencyRequest]:
    result: list[DependencyRequest] = []
    for line in lines:
        match = re.search(r'([A-Za-z0-9_.-]+)\s*=\s*"([^"]*)"', line.strip())
        if match:
            specifier = match.group(2) or None
            result.append(
                DependencyRequest(
                    ecosystem="pypi",
                    name=normalize_name(ecosystem="pypi", name=match.group(1)),
                    requested_specifier=specifier,
                    resolved_version=specifier[2:] if specifier and specifier.startswith("==") else None,
                    dependency_group="unknown",
                    source_file=path,
                )
            )
    return result


def _parse_pipfile_lock(path: str, lines: list[str]) -> list[DependencyRequest]:
    result: list[DependencyRequest] = []
    for line in lines:
        match = re.search(r'"([^"]+)"\s*:\s*\{.*"version"\s*:\s*"([^"]+)"', line)
        if match:
            specifier = match.group(2)
            result.append(
                DependencyRequest(
                    ecosystem="pypi",
                    name=normalize_name(ecosystem="pypi", name=match.group(1)),
                    requested_specifier=specifier,
                    resolved_version=specifier[2:] if specifier.startswith("==") else None,
                    dependency_group="transitive",
                    source_file=path,
                )
            )
    return result


def extract_dependency_changes(
    *,
    pr_diff: str,
    head_files: dict[str, str] | None = None,
    baseline_snapshot: dict | None = None,
) -> ExtractedChanges:
    result = ExtractedChanges()
    head_files = head_files or {}
    del baseline_snapshot
    for file_diff in parse_unified_diff(pr_diff or ""):
        path = file_diff.new_path or file_diff.old_path
        if not path or path == "/dev/null" or not is_dependency_file_path(path):
            continue
        result.had_supported_dependency_file = True
        result.changed_files.append(path)
        lines = added_lines(file_diff)
        basename = _basename(path)
        content = head_files.get(path)
        try:
            if basename == "package.json":
                result.packages.extend(_parse_package_json(path, lines, content, result.parser_warnings))
            elif basename == "requirements.txt":
                result.packages.extend(_parse_requirements(path, lines))
            elif basename == "pyproject.toml":
                result.packages.extend(_parse_pyproject(path, lines, content, result.parser_warnings))
            elif basename == "package-lock.json":
                result.packages.extend(_parse_package_lock(path, lines))
            elif basename == "poetry.lock":
                result.packages.extend(_parse_poetry_lock(path, lines))
            elif basename == "Pipfile":
                result.packages.extend(_parse_pipfile(path, lines))
            elif basename == "Pipfile.lock":
                result.packages.extend(_parse_pipfile_lock(path, lines))
        except Exception:
            result.parser_warnings.append(f"parser_uncertain:{path}")
    result.changed_files = sorted(dict.fromkeys(result.changed_files))
    result.packages = _dedupe(result.packages)
    manifest_files = {"package.json", "requirements.txt", "pyproject.toml", "Pipfile"}
    result.lockfile_only = bool(result.changed_files) and all(
        _basename(path) not in manifest_files for path in result.changed_files
    )
    return result


def _sca_path_eligible(path: str) -> bool:
    normalized = (path or "").replace("\\", "/")
    parts = normalized.split("/")
    if any(segment in _SCA_IGNORED_SEGMENTS for segment in parts):
        return False
    last = parts[-1] if parts else ""
    if last in _SCA_IGNORED_BASENAMES:
        return False
    if last.endswith(".min.js"):
        return False
    if last in DEPENDENCY_FILE_BASENAMES:
        return True
    lower = last.lower()
    return any(lower.endswith(ext) for ext in _SCA_SOURCE_EXTENSIONS)


def is_sca_source_path(path: str) -> bool:
    return _sca_path_eligible(path)


def select_sca_source_files(
    *,
    head_files: dict[str, str] | None,
    max_files: int,
    max_total_bytes: int,
) -> dict[str, str]:
    """Return a deterministic, capped slice of files for SCA v3 modules.

    Selection rules:

    * Always include lockfile/manifest files and supported source files.
    * Sort paths lexicographically.
    * Enforce ``max_files`` and ``max_total_bytes`` caps.
    * Exclude reachability-ignored directories and lock-only artifacts
      (``yarn.lock``, ``pnpm-lock.yaml``, etc.).
    """
    if not head_files:
        return {}
    selected: dict[str, str] = {}
    total_bytes = 0
    for path in sorted(head_files.keys()):
        if not _sca_path_eligible(path):
            continue
        content = head_files.get(path) or ""
        size = len(content.encode("utf-8", errors="replace"))
        if len(selected) >= max_files:
            break
        if total_bytes + size > max_total_bytes:
            break
        selected[path] = content
        total_bytes += size
    return selected
