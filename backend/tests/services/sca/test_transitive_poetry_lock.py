"""Spec §9.2 — poetry.lock parsing."""

from __future__ import annotations

from services.sca.transitive import build_dependency_graph_from_files, parse_poetry_lock

_POETRY_LOCK = """
[[package]]
name = "requests"
version = "2.31.0"
description = "x"
category = "main"
optional = false
[package.dependencies]
urllib3 = ">=1.21.1,<3"
charset-normalizer = ">=2,<4"

[[package]]
name = "urllib3"
version = "2.2.0"
description = "x"
category = "main"
optional = false

[[package]]
name = "charset-normalizer"
version = "3.3.2"
description = "x"
category = "main"
optional = false

[[package]]
name = "pytest"
version = "8.0.0"
description = "x"
category = "dev"
optional = false
"""

_PYPROJECT = """
[tool.poetry.dependencies]
python = "^3.11"
requests = "^2.31"
"""


def test_parses_repeated_package_blocks_and_edges():
    result = parse_poetry_lock("poetry.lock", _POETRY_LOCK)
    names = {key[0] for key in result.graph.nodes.keys()}
    assert names == {"requests", "urllib3", "charset-normalizer", "pytest"}
    edges = result.graph.edges
    parent_key = ("requests", "2.31.0")
    children = edges.get(parent_key, set())
    assert ("urllib3", "2.2.0") in children, "edge requests -> urllib3 must exist"
    assert ("charset-normalizer", "3.3.2") in children


def test_uses_pyproject_roots_when_provided():
    result = parse_poetry_lock(
        "poetry.lock",
        _POETRY_LOCK,
        pyproject_content=_PYPROJECT,
    )
    assert ("requests", "2.31.0") in result.graph.roots
    assert ("pytest", "8.0.0") not in result.graph.roots, "pytest is not declared in pyproject => must not be a root"


def test_falls_back_to_no_incoming_edge_roots_when_no_pyproject():
    result = parse_poetry_lock("poetry.lock", _POETRY_LOCK)
    assert ("requests", "2.31.0") in result.graph.roots
    assert ("pytest", "8.0.0") in result.graph.roots, "without pyproject, packages with no incoming edge must be roots"
    assert ("urllib3", "2.2.0") not in result.graph.roots
    assert ("charset-normalizer", "3.3.2") not in result.graph.roots


def test_dispatch_through_build_dependency_graph_from_files():
    result = build_dependency_graph_from_files(
        files={"poetry.lock": _POETRY_LOCK, "pyproject.toml": _PYPROJECT},
        package_manager="poetry",
    )
    assert result.graph.metadata.lockfile_kind == "poetry-lock"
    assert ("requests", "2.31.0") in result.graph.roots
