"""Deterministic detection stage for ``secure_graph_review``.

Runs every rule in :data:`RULE_CATALOG` against a fully-linked
:class:`CodeGraph` plus its owning :class:`VirtualRepo`, and packages results
into :class:`DetectedFinding` entries that include:

- the raw :class:`GraphFinding`
- the :class:`RuleSpec` that produced it (for category / severity / fix hints)
- a :class:`Location` describing where to anchor the finding in the IDE
  (``relpath:startLine-endLine``), preferring the sink node's location and
  falling back to the source node or a synthetic ``file:`` id for file-scope
  rules (secrets, CORS config, etc.)

The service layer is responsible for triage / PERIL / suggested-revision
mapping; this file stays deterministic and Pydantic-free at the edges for
easy testing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from services.mcp_security.graph_review.indexer.virtual_repo import VirtualRepo
from services.mcp_security.graph_review.rules import RULE_CATALOG, RuleSpec, run_all_rules
from services.mcp_security.graph_review.rules._helpers import Location, node_location
from services.mcp_security.graph_review.schema import CodeGraph, GraphFinding

_FILE_NODE_ID_RE = re.compile(r"^file:(?P<file>[^:]+):line:(?P<line>\d+)$")


def _resolve_location(
    *,
    graph: CodeGraph,
    finding: GraphFinding,
) -> Location:
    """Pick the best Location for a finding.

    Order of preference:

    1. synthetic ``file:<rel>:line:<n>`` ids carry explicit line info
    2. nodes that have an actual ``start_line`` (functions, endpoints, params)
    3. nodes with only a ``file_path`` (module / data-store / log-sink stubs)
    4. ``:0-0`` fallback
    """
    candidates = [finding.sink_node, finding.source_node, *finding.path]

    # Pass 0: synthetic ids always win; they are emitted by file-scope rules.
    for candidate_id in candidates:
        match = _FILE_NODE_ID_RE.match(candidate_id)
        if match:
            line = int(match.group("line"))
            return Location(file=match.group("file"), start=line, end=line)

    # Pass 1: nodes with explicit start_line.
    for candidate_id in candidates:
        node = graph.get_node(candidate_id)
        if node and node.start_line:
            return Location(
                file=node.file_path or "",
                start=node.start_line,
                end=node.end_line or node.start_line,
            )

    # Pass 2: any node with a file_path.
    for candidate_id in candidates:
        node = graph.get_node(candidate_id)
        loc = node_location(node)
        if loc is not None:
            return loc

    return Location(file="", start=0, end=0)


@dataclass(frozen=True)
class DetectedFinding:
    """Deterministic detection result; one per raw rule hit."""

    spec: RuleSpec
    finding: GraphFinding
    location: Location

    @property
    def rule_id(self) -> str:
        return self.spec.rule_id

    @property
    def category(self) -> str:
        return self.spec.category

    @property
    def where(self) -> str:
        return self.location.where


def run_detectors(
    *,
    graph: CodeGraph,
    repo: VirtualRepo,
) -> list[DetectedFinding]:
    """Run every rule in the catalog, returning de-duplicated findings.

    Duplicates are defined as ``(rule_id, where, sink_node)``; rules that
    emit multiple findings for the same sink (e.g. repeated regex matches in
    a single function body) are collapsed to the first hit.
    """
    seen: set[tuple[str, str, str]] = set()
    out: list[DetectedFinding] = []
    for spec, finding in run_all_rules(graph=graph, repo=repo):
        loc = _resolve_location(graph=graph, finding=finding)
        key = (spec.rule_id, loc.where, finding.sink_node)
        if key in seen:
            continue
        seen.add(key)
        out.append(DetectedFinding(spec=spec, finding=finding, location=loc))
    return out


__all__ = [
    "DetectedFinding",
    "Location",
    "RULE_CATALOG",
    "RuleSpec",
    "run_detectors",
]
