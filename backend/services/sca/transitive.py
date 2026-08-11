"""Deterministic dependency graph analysis for SCA v3.

Parses lockfiles (npm package-lock.json v2/v3, poetry.lock, Pipfile.lock,
requirements.txt) into bounded, deterministic dependency graphs. No network
calls; no LLM calls. Truncation is deterministic by lexicographic ordering.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Literal

import tomllib

from services.sca._metrics import emit_metric
from services.sca.models import (
    LOCKFILE_KIND,
    DependencyGraphMetadata,
    DependencyPath,
    DependencyPathNode,
    DependencyRequest,
)
from services.sca.versioning import normalize_name

GraphEcosystem = Literal["npm", "pypi"]
PackageGroup = Literal["runtime", "dev", "optional", "transitive", "unknown"]

_logger = logging.getLogger(__name__)

DEFAULT_MAX_NODES = int(os.getenv("SCA_TRANSITIVE_MAX_NODES", "5000"))
DEFAULT_MAX_EDGES = int(os.getenv("SCA_TRANSITIVE_MAX_EDGES", "20000"))


@dataclass(frozen=True, order=True)
class PackageNode:
    ecosystem: GraphEcosystem
    name: str
    version: str | None
    dependency_group: PackageGroup = "unknown"
    source_file: str | None = None


@dataclass(frozen=True, order=True)
class DependencyEdge:
    parent: PackageNode
    child: PackageNode
    relationship: Literal["requires", "dev", "optional", "unknown"] = "requires"


@dataclass
class DependencyGraph:
    ecosystem: GraphEcosystem
    nodes: dict[tuple[str, str | None], PackageNode] = field(default_factory=dict)
    edges: dict[tuple[str, str | None], set[tuple[str, str | None]]] = field(default_factory=dict)
    roots: set[tuple[str, str | None]] = field(default_factory=set)
    metadata: DependencyGraphMetadata = field(default_factory=DependencyGraphMetadata)


@dataclass(frozen=True)
class GraphBuildResult:
    graph: DependencyGraph
    packages: list[DependencyRequest]


def _node_key(name: str, version: str | None) -> tuple[str, str | None]:
    return (name, version)


def _ecosystem_for(filename: str) -> GraphEcosystem | None:
    if filename in {"package-lock.json", "package.json"}:
        return "npm"
    if filename in {"poetry.lock", "Pipfile.lock", "requirements.txt", "pyproject.toml"}:
        return "pypi"
    return None


def _basename(path: str) -> str:
    return PurePosixPath((path or "").replace("\\", "/")).name


def _add_node(
    graph: DependencyGraph,
    *,
    node: PackageNode,
    max_nodes: int,
) -> bool:
    key = _node_key(node.name, node.version)
    if key in graph.nodes:
        return True
    if len(graph.nodes) >= max_nodes:
        graph.metadata.truncated = True
        return False
    graph.nodes[key] = node
    return True


def _add_edge(
    graph: DependencyGraph,
    *,
    parent_key: tuple[str, str | None],
    child_key: tuple[str, str | None],
    max_edges: int,
) -> bool:
    bucket = graph.edges.setdefault(parent_key, set())
    if child_key in bucket:
        return True
    current_edge_count = sum(len(values) for values in graph.edges.values())
    if current_edge_count >= max_edges:
        graph.metadata.truncated = True
        bucket.discard(child_key)
        return False
    bucket.add(child_key)
    return True


def _request_for(node: PackageNode) -> DependencyRequest:
    return DependencyRequest(
        ecosystem=node.ecosystem,
        name=node.name,
        requested_specifier=f"=={node.version}" if (node.ecosystem == "pypi" and node.version) else node.version,
        resolved_version=node.version,
        dependency_group=node.dependency_group,
        source_file=node.source_file,
    )


def _finalize_metadata(graph: DependencyGraph) -> None:
    graph.metadata.node_count = len(graph.nodes)
    graph.metadata.edge_count = sum(len(values) for values in graph.edges.values())


# ---------------------------------------------------------------------------
# package-lock.json
# ---------------------------------------------------------------------------


def _npm_name_from_path(path_key: str, payload: dict) -> str | None:
    declared = payload.get("name")
    if isinstance(declared, str) and declared:
        return normalize_name(ecosystem="npm", name=declared)
    if not path_key:
        return None
    pieces = path_key.split("node_modules/")
    last = pieces[-1].strip("/")
    if not last:
        return None
    if last.startswith("@"):
        if "/" not in last:
            return None
        scope, _, rest = last.partition("/")
        name = rest.split("/", 1)[0]
        return normalize_name(ecosystem="npm", name=f"{scope}/{name}")
    name = last.split("/", 1)[0]
    return normalize_name(ecosystem="npm", name=name)


def _npm_segments(path_key: str) -> list[str]:
    if not path_key:
        return []
    pieces = path_key.split("node_modules/")
    cleaned: list[str] = []
    for piece in pieces:
        piece = piece.strip("/")
        if not piece:
            continue
        if piece.startswith("@"):
            scope, _, rest = piece.partition("/")
            if not rest:
                continue
            name = rest.split("/", 1)[0]
            cleaned.append(f"{scope}/{name}")
        else:
            cleaned.append(piece.split("/", 1)[0])
    return cleaned


def _npm_resolve_child(
    *,
    parent_path: str,
    child_name: str,
    packages: dict[str, dict],
) -> str | None:
    """Resolve nearest installed version of ``child_name`` from ``parent_path``.

    Walk up the parent's node_modules ancestors and pick the first matching
    installed version, mirroring npm's resolution rules.
    """
    segments = _npm_segments(parent_path)
    while True:
        prefix_segments = segments[:]
        candidate_path = "/".join(f"node_modules/{seg}" for seg in prefix_segments + [child_name])
        if candidate_path in packages:
            payload = packages.get(candidate_path) or {}
            version = payload.get("version")
            return str(version) if version else None
        if not segments:
            break
        segments.pop()
    fallback_path = f"node_modules/{child_name}"
    payload = packages.get(fallback_path) or {}
    version = payload.get("version")
    return str(version) if version else None


def parse_package_lock(
    path: str,
    content: str,
    *,
    max_nodes: int = DEFAULT_MAX_NODES,
    max_edges: int = DEFAULT_MAX_EDGES,
) -> GraphBuildResult:
    graph = DependencyGraph(ecosystem="npm")
    graph.metadata.lockfile_kind = "package-lock"
    graph.metadata.source_files = [path]
    try:
        payload = json.loads(content)
    except Exception as exc:
        graph.metadata.parser_warnings.append(f"transitive_parse_failed:{path}")
        _logger.warning("sca.transitive.parse_failed path=%s error=%s", path, exc.__class__.__name__)
        _finalize_metadata(graph)
        return GraphBuildResult(graph=graph, packages=[])

    packages_section = payload.get("packages")
    if not isinstance(packages_section, dict):
        graph.metadata.parser_warnings.append(f"transitive_parse_failed:{path}")
        _finalize_metadata(graph)
        return GraphBuildResult(graph=graph, packages=[])

    root_payload = packages_section.get("", {}) or {}
    direct_dep_names: set[str] = set()
    for section in ("dependencies", "devDependencies", "optionalDependencies"):
        deps = root_payload.get(section) or {}
        if isinstance(deps, dict):
            for name in deps.keys():
                direct_dep_names.add(normalize_name(ecosystem="npm", name=name))

    sorted_paths = sorted(packages_section.keys())
    path_to_node: dict[str, tuple[str, str | None]] = {}
    for package_path in sorted_paths:
        if package_path == "":
            continue
        pkg_payload = packages_section.get(package_path) or {}
        if not isinstance(pkg_payload, dict):
            continue
        name = _npm_name_from_path(package_path, pkg_payload)
        if not name:
            continue
        version = pkg_payload.get("version")
        version_str = str(version) if version else None
        is_dev = bool(pkg_payload.get("dev"))
        is_optional = bool(pkg_payload.get("optional"))
        if name in direct_dep_names:
            group: PackageGroup = "runtime"
            if is_dev:
                group = "dev"
            elif is_optional:
                group = "optional"
        else:
            group = "transitive"
        node = PackageNode(
            ecosystem="npm",
            name=name,
            version=version_str,
            dependency_group=group,
            source_file=path,
        )
        if not _add_node(graph, node=node, max_nodes=max_nodes):
            graph.metadata.parser_warnings.append(f"transitive_truncated:{path}")
            break
        key = _node_key(name, version_str)
        path_to_node[package_path] = key
        if name in direct_dep_names:
            graph.roots.add(key)

    truncated_edges = False
    for package_path in sorted(path_to_node.keys()):
        pkg_payload = packages_section.get(package_path) or {}
        parent_key = path_to_node[package_path]
        for section in ("dependencies", "optionalDependencies", "peerDependencies"):
            deps = pkg_payload.get(section) or {}
            if not isinstance(deps, dict):
                continue
            for child_name in sorted(deps.keys()):
                normalized_child = normalize_name(ecosystem="npm", name=child_name)
                resolved_version = _npm_resolve_child(
                    parent_path=package_path,
                    child_name=child_name,
                    packages=packages_section,
                )
                child_key = _node_key(normalized_child, resolved_version)
                if child_key not in graph.nodes:
                    fallback = PackageNode(
                        ecosystem="npm",
                        name=normalized_child,
                        version=resolved_version,
                        dependency_group="transitive",
                        source_file=path,
                    )
                    if not _add_node(graph, node=fallback, max_nodes=max_nodes):
                        graph.metadata.parser_warnings.append(f"transitive_truncated:{path}")
                        truncated_edges = True
                        break
                if not _add_edge(graph, parent_key=parent_key, child_key=child_key, max_edges=max_edges):
                    graph.metadata.parser_warnings.append(f"transitive_truncated:{path}")
                    truncated_edges = True
                    break
            if truncated_edges:
                break
        if truncated_edges:
            break

    _finalize_metadata(graph)
    requests = _requests_from_graph(graph)
    return GraphBuildResult(graph=graph, packages=requests)


# ---------------------------------------------------------------------------
# poetry.lock
# ---------------------------------------------------------------------------


def _strip_specifier(value: str) -> str:
    cleaned = value.strip()
    while cleaned and cleaned[0] in {"=", ">", "<", "~", "^", "!"}:
        cleaned = cleaned[1:].strip()
    return cleaned.split(",", 1)[0].strip()


def _poetry_dep_names(payload: object) -> list[str]:
    if isinstance(payload, dict):
        return sorted(str(name) for name in payload.keys())
    if isinstance(payload, list):
        names: list[str] = []
        for item in payload:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                names.append(item["name"])
        return sorted(names)
    return []


def _pyproject_direct_names(content: str) -> set[str]:
    direct: set[str] = set()
    try:
        payload = tomllib.loads(content)
    except Exception:
        return direct
    project = payload.get("project") or {}
    for entry in project.get("dependencies") or []:
        if isinstance(entry, str):
            stripped = entry.strip()
            base = stripped.split(";", 1)[0].split("[", 1)[0]
            base = base.split("==")[0].split(">=")[0].split("<=")[0].split("~=")[0].split(">")[0].split("<")[0].strip()
            if base:
                direct.add(normalize_name(ecosystem="pypi", name=base))
    poetry = (payload.get("tool") or {}).get("poetry") or {}
    for section in ("dependencies", "dev-dependencies"):
        deps = poetry.get(section) or {}
        if isinstance(deps, dict):
            for name in deps.keys():
                if str(name).lower() == "python":
                    continue
                direct.add(normalize_name(ecosystem="pypi", name=str(name)))
    groups = poetry.get("group") or {}
    if isinstance(groups, dict):
        for group in groups.values():
            if isinstance(group, dict):
                for name in (group.get("dependencies") or {}).keys():
                    if str(name).lower() == "python":
                        continue
                    direct.add(normalize_name(ecosystem="pypi", name=str(name)))
    return direct


def parse_poetry_lock(
    path: str,
    content: str,
    *,
    max_nodes: int = DEFAULT_MAX_NODES,
    max_edges: int = DEFAULT_MAX_EDGES,
    pyproject_content: str | None = None,
) -> GraphBuildResult:
    graph = DependencyGraph(ecosystem="pypi")
    graph.metadata.lockfile_kind = "poetry-lock"
    graph.metadata.source_files = [path]
    try:
        payload = tomllib.loads(content)
    except Exception as exc:
        graph.metadata.parser_warnings.append(f"transitive_parse_failed:{path}")
        _logger.warning("sca.transitive.parse_failed path=%s error=%s", path, exc.__class__.__name__)
        _finalize_metadata(graph)
        return GraphBuildResult(graph=graph, packages=[])

    raw_packages = payload.get("package") or []
    if not isinstance(raw_packages, list):
        _finalize_metadata(graph)
        return GraphBuildResult(graph=graph, packages=[])

    sorted_packages = sorted(raw_packages, key=lambda item: str(item.get("name") or "").lower())
    name_to_key: dict[str, tuple[str, str | None]] = {}
    truncated = False
    for entry in sorted_packages:
        if not isinstance(entry, dict):
            continue
        raw_name = entry.get("name")
        if not isinstance(raw_name, str) or not raw_name:
            continue
        normalized = normalize_name(ecosystem="pypi", name=raw_name)
        version = entry.get("version")
        version_str = str(version) if version else None
        category = str(entry.get("category") or "").lower()
        is_optional = bool(entry.get("optional"))
        if category == "dev":
            group: PackageGroup = "dev"
        elif is_optional:
            group = "optional"
        else:
            group = "runtime"
        node = PackageNode(
            ecosystem="pypi",
            name=normalized,
            version=version_str,
            dependency_group=group,
            source_file=path,
        )
        if not _add_node(graph, node=node, max_nodes=max_nodes):
            graph.metadata.parser_warnings.append(f"transitive_truncated:{path}")
            truncated = True
            break
        name_to_key[normalized] = _node_key(normalized, version_str)

    if not truncated:
        for entry in sorted_packages:
            if not isinstance(entry, dict):
                continue
            raw_name = entry.get("name")
            if not isinstance(raw_name, str) or not raw_name:
                continue
            normalized_parent = normalize_name(ecosystem="pypi", name=raw_name)
            parent_key = name_to_key.get(normalized_parent)
            if parent_key is None:
                continue
            for child_raw in _poetry_dep_names(entry.get("dependencies")):
                normalized_child = normalize_name(ecosystem="pypi", name=child_raw)
                if normalized_child == "python":
                    continue
                child_key = name_to_key.get(normalized_child)
                if child_key is None:
                    placeholder = PackageNode(
                        ecosystem="pypi",
                        name=normalized_child,
                        version=None,
                        dependency_group="transitive",
                        source_file=path,
                    )
                    if not _add_node(graph, node=placeholder, max_nodes=max_nodes):
                        graph.metadata.parser_warnings.append(f"transitive_truncated:{path}")
                        truncated = True
                        break
                    child_key = _node_key(normalized_child, None)
                    name_to_key[normalized_child] = child_key
                if not _add_edge(graph, parent_key=parent_key, child_key=child_key, max_edges=max_edges):
                    graph.metadata.parser_warnings.append(f"transitive_truncated:{path}")
                    truncated = True
                    break
            if truncated:
                break

    declared_direct: set[str] = set()
    if pyproject_content:
        declared_direct = _pyproject_direct_names(pyproject_content)
    if declared_direct:
        for declared in sorted(declared_direct):
            key = name_to_key.get(declared)
            if key is not None:
                graph.roots.add(key)
        for declared in sorted(declared_direct):
            key = name_to_key.get(declared)
            if key is not None and key in graph.nodes:
                node = graph.nodes[key]
                if node.dependency_group == "transitive":
                    graph.nodes[key] = PackageNode(
                        ecosystem=node.ecosystem,
                        name=node.name,
                        version=node.version,
                        dependency_group="runtime",
                        source_file=node.source_file,
                    )
    else:
        all_keys = set(graph.nodes.keys())
        children = {child for bucket in graph.edges.values() for child in bucket}
        for key in sorted(all_keys - children):
            graph.roots.add(key)

    _finalize_metadata(graph)
    requests = _requests_from_graph(graph)
    return GraphBuildResult(graph=graph, packages=requests)


# ---------------------------------------------------------------------------
# Pipfile.lock
# ---------------------------------------------------------------------------


def parse_pipfile_lock(
    path: str,
    content: str,
    *,
    max_nodes: int = DEFAULT_MAX_NODES,
    max_edges: int = DEFAULT_MAX_EDGES,
) -> GraphBuildResult:
    graph = DependencyGraph(ecosystem="pypi")
    graph.metadata.lockfile_kind = "pipfile-lock"
    graph.metadata.source_files = [path]
    try:
        payload = json.loads(content)
    except Exception as exc:
        graph.metadata.parser_warnings.append(f"transitive_parse_failed:{path}")
        _logger.warning("sca.transitive.parse_failed path=%s error=%s", path, exc.__class__.__name__)
        _finalize_metadata(graph)
        return GraphBuildResult(graph=graph, packages=[])

    truncated = False
    for section, group in (("default", "runtime"), ("develop", "dev")):
        bucket = payload.get(section) or {}
        if not isinstance(bucket, dict):
            continue
        for raw_name in sorted(bucket.keys()):
            entry = bucket.get(raw_name) or {}
            if not isinstance(entry, dict):
                continue
            normalized = normalize_name(ecosystem="pypi", name=str(raw_name))
            raw_version = entry.get("version")
            version_str: str | None = None
            if isinstance(raw_version, str):
                version_str = raw_version[2:] if raw_version.startswith("==") else raw_version
                version_str = version_str or None
            node = PackageNode(
                ecosystem="pypi",
                name=normalized,
                version=version_str,
                dependency_group=group,  # type: ignore[arg-type]
                source_file=path,
            )
            if not _add_node(graph, node=node, max_nodes=max_nodes):
                graph.metadata.parser_warnings.append(f"transitive_truncated:{path}")
                truncated = True
                break
            graph.roots.add(_node_key(normalized, version_str))
        if truncated:
            break

    graph.metadata.parser_warnings.append(f"transitive_edges_unavailable:{path}")
    _finalize_metadata(graph)
    requests = _requests_from_graph(graph)
    return GraphBuildResult(graph=graph, packages=requests)


# ---------------------------------------------------------------------------
# requirements.txt
# ---------------------------------------------------------------------------


def parse_requirements(
    path: str,
    content: str,
    *,
    max_nodes: int = DEFAULT_MAX_NODES,
) -> GraphBuildResult:
    graph = DependencyGraph(ecosystem="pypi")
    graph.metadata.lockfile_kind = "requirements"
    graph.metadata.source_files = [path]
    seen: set[str] = set()
    parsed_lines: list[tuple[str, str | None, str | None]] = []
    for raw_line in content.splitlines():
        cleaned = raw_line.split("#", 1)[0].strip()
        if not cleaned or cleaned.startswith(("-", "--")):
            continue
        token, _, rest = cleaned.partition("==")
        if rest:
            specifier = f"=={rest.strip()}"
            version = rest.strip() or None
        else:
            spec_match = _split_specifier(cleaned)
            if spec_match is None:
                continue
            token, specifier = spec_match
            version = None
        normalized = normalize_name(ecosystem="pypi", name=token.strip())
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        parsed_lines.append((normalized, specifier, version))
    parsed_lines.sort(key=lambda item: item[0])
    for normalized, specifier, version in parsed_lines:
        node = PackageNode(
            ecosystem="pypi",
            name=normalized,
            version=version,
            dependency_group="runtime",
            source_file=path,
        )
        if not _add_node(graph, node=node, max_nodes=max_nodes):
            graph.metadata.parser_warnings.append(f"transitive_truncated:{path}")
            break
        graph.roots.add(_node_key(normalized, version))
    _finalize_metadata(graph)
    requests: list[DependencyRequest] = []
    for _, node in sorted(graph.nodes.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        original_specifier = next(
            (spec for name, spec, ver in parsed_lines if name == node.name and ver == node.version),
            None,
        )
        requests.append(
            DependencyRequest(
                ecosystem="pypi",
                name=node.name,
                requested_specifier=original_specifier,
                resolved_version=node.version,
                dependency_group=node.dependency_group,
                source_file=node.source_file,
            )
        )
    return GraphBuildResult(graph=graph, packages=requests)


def _split_specifier(text: str) -> tuple[str, str | None] | None:
    for op in (">=", "<=", "~=", "!=", ">", "<", "="):
        if op in text:
            name, _, rest = text.partition(op)
            return name, f"{op}{rest.strip()}" if rest else op
    return text, None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _requests_from_graph(graph: DependencyGraph) -> list[DependencyRequest]:
    items: list[DependencyRequest] = []
    for key in sorted(graph.nodes.keys(), key=lambda kv: (kv[0], kv[1] or "")):
        node = graph.nodes[key]
        items.append(_request_for(node))
    return items


def relationship_for(
    *,
    graph: DependencyGraph | None,
    name: str,
    version: str | None,
) -> Literal["direct", "transitive", "unknown"]:
    if graph is None:
        return "unknown"
    key = _node_key(name, version)
    if key in graph.roots:
        return "direct"
    if key in graph.nodes:
        return "transitive"
    fallback_key = _node_key(name, None)
    if fallback_key in graph.roots:
        return "direct"
    if fallback_key in graph.nodes:
        return "transitive"
    for existing_key in graph.nodes.keys():
        if existing_key[0] == name:
            if existing_key in graph.roots:
                return "direct"
            return "transitive"
    return "unknown"


def find_dependency_paths(
    *,
    graph: DependencyGraph,
    target_name: str,
    target_version: str | None,
    max_paths: int = 8,
    max_depth: int = 32,
) -> list[DependencyPath]:
    target_key = _node_key(target_name, target_version)
    if target_key not in graph.nodes:
        if _node_key(target_name, None) in graph.nodes:
            target_key = _node_key(target_name, None)
        else:
            for key in graph.nodes.keys():
                if key[0] == target_name:
                    target_key = key
                    break
            else:
                return []

    parents: dict[tuple[str, str | None], set[tuple[str, str | None]]] = {}
    for parent_key, child_keys in graph.edges.items():
        for child_key in child_keys:
            parents.setdefault(child_key, set()).add(parent_key)

    paths: list[DependencyPath] = []
    queue: deque[tuple[tuple[str, str | None], list[tuple[str, str | None]], set[tuple[str, str | None]]]] = deque()
    queue.append((target_key, [target_key], {target_key}))
    while queue and len(paths) < max_paths:
        current_key, trail, visited = queue.popleft()
        if len(trail) > max_depth:
            continue
        if current_key in graph.roots or current_key not in parents:
            ordered = list(reversed(trail))
            nodes: list[DependencyPathNode] = []
            for key in ordered:
                node = graph.nodes.get(key)
                if node is None:
                    continue
                nodes.append(
                    DependencyPathNode(
                        ecosystem=node.ecosystem,
                        name=node.name,
                        version=node.version,
                        dependency_group=node.dependency_group,
                    )
                )
            truncated = len(trail) > max_depth
            paths.append(DependencyPath(nodes=nodes, truncated=truncated))
            continue
        for parent_key in sorted(parents.get(current_key, set())):
            if parent_key in visited:
                continue
            new_visited = set(visited)
            new_visited.add(parent_key)
            queue.append((parent_key, trail + [parent_key], new_visited))

    paths.sort(
        key=lambda candidate: (
            len(candidate.nodes),
            tuple((node.name, node.version or "") for node in candidate.nodes),
        )
    )
    return paths[:max_paths]


def build_dependency_graph_from_files(
    *,
    files: dict[str, str],
    package_manager: str,
    max_nodes: int | None = None,
    max_edges: int | None = None,
) -> GraphBuildResult:
    nodes_cap = max_nodes if max_nodes is not None else DEFAULT_MAX_NODES
    edges_cap = max_edges if max_edges is not None else DEFAULT_MAX_EDGES
    sorted_files = dict(sorted(files.items()))

    pyproject_content: str | None = None
    for path, content in sorted_files.items():
        if _basename(path) == "pyproject.toml":
            pyproject_content = content
            break

    parsers: list[tuple[str, str, GraphEcosystem, LOCKFILE_KIND]] = []
    for path in sorted_files.keys():
        basename = _basename(path)
        if basename == "package-lock.json":
            parsers.append((path, basename, "npm", "package-lock"))
        elif basename == "poetry.lock":
            parsers.append((path, basename, "pypi", "poetry-lock"))
        elif basename == "Pipfile.lock":
            parsers.append((path, basename, "pypi", "pipfile-lock"))
        elif basename == "requirements.txt":
            parsers.append((path, basename, "pypi", "requirements"))

    if not parsers:
        empty = DependencyGraph(ecosystem=_ecosystem_from_manager(package_manager))
        empty.metadata.lockfile_kind = "none"
        _finalize_metadata(empty)
        return GraphBuildResult(graph=empty, packages=[])

    chosen = parsers[0]
    path, basename, ecosystem, lockfile_kind = chosen
    content = sorted_files.get(path, "")
    if basename == "package-lock.json":
        return parse_package_lock(path, content, max_nodes=nodes_cap, max_edges=edges_cap)
    if basename == "poetry.lock":
        return parse_poetry_lock(
            path,
            content,
            max_nodes=nodes_cap,
            max_edges=edges_cap,
            pyproject_content=pyproject_content,
        )
    if basename == "Pipfile.lock":
        return parse_pipfile_lock(path, content, max_nodes=nodes_cap, max_edges=edges_cap)
    if basename == "requirements.txt":
        return parse_requirements(path, content, max_nodes=nodes_cap)
    empty = DependencyGraph(ecosystem=ecosystem)
    empty.metadata.lockfile_kind = lockfile_kind
    _finalize_metadata(empty)
    return GraphBuildResult(graph=empty, packages=[])


def _ecosystem_from_manager(package_manager: str) -> GraphEcosystem:
    if package_manager == "npm":
        return "npm"
    return "pypi"


# ---------------------------------------------------------------------------
# Engine-facing analyzer
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TransitiveBuildResult:
    graph: DependencyGraph
    packages: list[DependencyRequest]


class TransitiveAnalyzer:
    """Protocol-shaped class used as a test seam in the engine."""

    def build(
        self,
        *,
        files: dict[str, str],
        package_manager: str,
        verify_only: bool = False,
    ) -> TransitiveBuildResult:  # pragma: no cover - protocol declaration
        raise NotImplementedError


class DefaultTransitiveAnalyzer:
    def __init__(
        self,
        *,
        max_nodes: int | None = None,
        max_edges: int | None = None,
    ) -> None:
        self.max_nodes = max_nodes if max_nodes is not None else DEFAULT_MAX_NODES
        self.max_edges = max_edges if max_edges is not None else DEFAULT_MAX_EDGES

    def build(
        self,
        *,
        files: dict[str, str],
        package_manager: str,
        verify_only: bool = False,
    ) -> TransitiveBuildResult:
        started = time.perf_counter()
        result = build_dependency_graph_from_files(
            files=files or {},
            package_manager=package_manager,
            max_nodes=self.max_nodes,
            max_edges=self.max_edges,
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        kind = result.graph.metadata.lockfile_kind
        _logger.info(
            "sca.transitive.parse_exit lockfile_kind=%s nodes=%s edges=%s truncated=%s latency_ms=%s",
            kind,
            result.graph.metadata.node_count,
            result.graph.metadata.edge_count,
            result.graph.metadata.truncated,
            latency_ms,
        )
        if not verify_only:
            emit_metric(
                "sca_transitive_parse_total",
                labels={"lockfile_kind": kind, "package_manager": package_manager},
            )
            emit_metric(
                "sca_transitive_parse_latency_ms",
                value=float(latency_ms),
                labels={"lockfile_kind": kind},
            )
            emit_metric(
                "sca_transitive_graph_nodes",
                value=float(result.graph.metadata.node_count),
                labels={"lockfile_kind": kind},
            )
            emit_metric(
                "sca_transitive_graph_edges",
                value=float(result.graph.metadata.edge_count),
                labels={"lockfile_kind": kind},
            )
            if result.graph.metadata.truncated:
                emit_metric(
                    "sca_transitive_graph_truncated_total",
                    labels={"lockfile_kind": kind},
                )
        return TransitiveBuildResult(graph=result.graph, packages=result.packages)


__all__ = [
    "DEFAULT_MAX_EDGES",
    "DEFAULT_MAX_NODES",
    "DefaultTransitiveAnalyzer",
    "DependencyEdge",
    "DependencyGraph",
    "GraphBuildResult",
    "PackageNode",
    "TransitiveAnalyzer",
    "TransitiveBuildResult",
    "build_dependency_graph_from_files",
    "find_dependency_paths",
    "parse_package_lock",
    "parse_pipfile_lock",
    "parse_poetry_lock",
    "parse_requirements",
    "relationship_for",
]
