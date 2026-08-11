"""Spec §9.2 — package-lock.json parsing (lockfileVersion 2 and 3)."""

from __future__ import annotations

import json

import pytest

from services.sca.models import DependencyGraphMetadata
from services.sca.transitive import DependencyGraph, PackageNode, find_dependency_paths, parse_package_lock


def _lockfile(version: int) -> str:
    payload = {
        "name": "demo",
        "version": "1.0.0",
        "lockfileVersion": version,
        "requires": True,
        "packages": {
            "": {
                "name": "demo",
                "version": "1.0.0",
                "dependencies": {
                    "express": "^4.0.0",
                    "@scope/util": "^1.0.0",
                },
            },
            "node_modules/express": {
                "version": "4.18.0",
                "dependencies": {"lodash": "^4.0.0"},
            },
            "node_modules/lodash": {"version": "4.17.21"},
            "node_modules/@scope/util": {
                "version": "1.2.3",
                "dependencies": {"lodash": "^4.0.0"},
            },
        },
    }
    return json.dumps(payload)


@pytest.mark.parametrize("lockfile_version", [2, 3])
def test_parses_lockfile_v2_and_v3(lockfile_version):
    result = parse_package_lock("package-lock.json", _lockfile(lockfile_version))

    names = {key[0] for key in result.graph.nodes.keys()}
    assert names == {"express", "lodash", "@scope/util"}, "expected exact node set for both lockfile versions"
    assert ("express", "4.18.0") in result.graph.roots, "express must be a root"
    assert ("@scope/util", "1.2.3") in result.graph.roots, "scoped pkg root preserved"
    assert ("lodash", "4.17.21") not in result.graph.roots, "lodash is transitive only"


def test_handles_scoped_packages():
    result = parse_package_lock("package-lock.json", _lockfile(3))
    nodes = {key[0]: graph_node for key, graph_node in result.graph.nodes.items()}
    assert "@scope/util" in nodes
    assert nodes["@scope/util"].dependency_group == "runtime"


def test_finds_deterministic_bfs_path_to_transitive_child():
    result = parse_package_lock("package-lock.json", _lockfile(3))
    paths = find_dependency_paths(
        graph=result.graph,
        target_name="lodash",
        target_version="4.17.21",
    )
    assert len(paths) >= 1, "expected at least one BFS path to lodash"
    rendered = [[(node.name, node.version) for node in path.nodes] for path in paths]
    # Sorted by length then lexical, so shortest path comes first; both
    # parents (@scope/util and express) are valid routes.
    shortest = rendered[0]
    assert shortest[-1] == ("lodash", "4.17.21"), "BFS path must end at the target node"
    assert shortest[0][0] in {"express", "@scope/util"}, "BFS root must be one of the direct dependencies"


def test_truncation_is_deterministic_when_caps_exceeded():
    result = parse_package_lock(
        "package-lock.json",
        _lockfile(3),
        max_nodes=2,
        max_edges=20,
    )
    assert result.graph.metadata.truncated is True, "expected truncated flag"
    assert any(warning.startswith("transitive_truncated:") for warning in result.graph.metadata.parser_warnings), (
        "truncation must emit a parser warning"
    )


def test_invalid_json_returns_empty_graph_with_warning():
    result = parse_package_lock("package-lock.json", "{not json")
    assert result.graph.metadata.node_count == 0
    assert any(warning.startswith("transitive_parse_failed:") for warning in result.graph.metadata.parser_warnings), (
        "invalid JSON must emit transitive_parse_failed warning"
    )
    assert result.packages == []


def test_cycle_does_not_revisit_nodes_or_loop_forever():
    graph = DependencyGraph(
        ecosystem="npm",
        metadata=DependencyGraphMetadata(lockfile_kind="package-lock"),
    )
    graph.nodes[("a", "1.0.0")] = PackageNode(ecosystem="npm", name="a", version="1.0.0")
    graph.nodes[("b", "1.0.0")] = PackageNode(ecosystem="npm", name="b", version="1.0.0")
    graph.edges[("a", "1.0.0")] = {("b", "1.0.0")}
    graph.edges[("b", "1.0.0")] = {("a", "1.0.0")}
    graph.roots.add(("a", "1.0.0"))

    paths = find_dependency_paths(
        graph=graph,
        target_name="b",
        target_version="1.0.0",
    )

    assert paths, "cyclic graphs must still yield a bounded path when a root exists"
    rendered = [(node.name, node.version) for node in paths[0].nodes]
    assert rendered == [("a", "1.0.0"), ("b", "1.0.0")]
