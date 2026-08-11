"""Spec §9.2 — Pipfile.lock parsing."""

from __future__ import annotations

import json

from services.sca.transitive import parse_pipfile_lock


def _pipfile_lock() -> str:
    return json.dumps(
        {
            "_meta": {"hash": {"sha256": "abc"}},
            "default": {
                "requests": {"version": "==2.31.0"},
                "urllib3": {"version": "==2.2.0"},
            },
            "develop": {
                "pytest": {"version": "==8.0.0"},
            },
        }
    )


def test_parses_default_and_develop_sections():
    result = parse_pipfile_lock("Pipfile.lock", _pipfile_lock())
    keys = result.graph.nodes.keys()
    assert ("requests", "2.31.0") in keys
    assert ("urllib3", "2.2.0") in keys
    assert ("pytest", "8.0.0") in keys


def test_marks_all_parsed_packages_as_roots():
    result = parse_pipfile_lock("Pipfile.lock", _pipfile_lock())
    for key in [("requests", "2.31.0"), ("pytest", "8.0.0")]:
        assert key in result.graph.roots, (
            f"Pipfile.lock packages must all be roots due to absent edge data; missing {key!r}"
        )


def test_records_warning_about_unavailable_transitive_edges():
    result = parse_pipfile_lock("Pipfile.lock", _pipfile_lock())
    assert any(
        warning.startswith("transitive_edges_unavailable:") for warning in result.graph.metadata.parser_warnings
    ), "Pipfile.lock parser must record transitive_edges_unavailable warning"


def test_dependency_groups_per_section():
    result = parse_pipfile_lock("Pipfile.lock", _pipfile_lock())
    nodes = result.graph.nodes
    assert nodes[("requests", "2.31.0")].dependency_group == "runtime"
    assert nodes[("pytest", "8.0.0")].dependency_group == "dev"
