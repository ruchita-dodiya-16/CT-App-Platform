"""Subgraph slicer for the LLM verifier.

Given a :class:`DetectedFinding` and the merged :class:`CodeGraph` + its
:class:`VirtualRepo`, produce a deterministic, size-bounded evidence bundle
for the ``secure_graph_verifier`` prompt. The bundle contains:

- a human-readable trace (``param → fn → sink``)
- the subgraph nodes and edges 1 hop around the finding path
- source snippets for every function on the path, up to a byte budget

The default budget is **12 000 bytes** of source text, tunable per call. The
slicer is pure: it reads only the graph and the repo, returns a
:class:`SubgraphSlice`, and never mutates inputs.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from services.mcp_security.graph_review.detector import DetectedFinding
from services.mcp_security.graph_review.indexer.virtual_repo import VirtualRepo
from services.mcp_security.graph_review.rules._helpers import function_body_text
from services.mcp_security.graph_review.schema import (
    CodeGraph,
    EdgeType,
    GraphEdge,
    GraphNode,
    NodeType,
)

DEFAULT_BYTE_BUDGET = 12_000
_MAX_SNIPPET_BYTES = 3_500
_PRIORITY_EDGE_TYPES: tuple[EdgeType, ...] = (
    EdgeType.FLOWS_TO,
    EdgeType.CALLS,
    EdgeType.QUERIES,
    EdgeType.EXTERNAL_REQUEST,
    EdgeType.WRITES,
    EdgeType.GUARDS,
    EdgeType.SANITIZES,
    EdgeType.RECEIVES_INPUT,
    EdgeType.CONTAINS,
    EdgeType.DEFINES,
)


@dataclass(frozen=True)
class SliceNode:
    id: str
    type: str
    name: str
    file: str | None
    start_line: int | None
    end_line: int | None
    qualified_name: str | None = None


@dataclass(frozen=True)
class SliceEdge:
    source: str
    target: str
    type: str


@dataclass(frozen=True)
class SliceCode:
    file: str
    start_line: int
    end_line: int
    node_id: str
    text: str
    truncated: bool = False


@dataclass(frozen=True)
class SubgraphSlice:
    rule_id: str
    rule_name: str
    category: str
    severity: str
    description: str
    trace: str
    missing_control: str
    nodes: list[SliceNode] = field(default_factory=list)
    edges: list[SliceEdge] = field(default_factory=list)
    code_snippets: list[SliceCode] = field(default_factory=list)
    total_bytes: int = 0


def _node_to_slice(node: GraphNode) -> SliceNode:
    return SliceNode(
        id=node.id,
        type=node.type.value,
        name=node.name,
        file=node.file_path,
        start_line=node.start_line,
        end_line=node.end_line,
        qualified_name=node.qualified_name,
    )


def _edge_to_slice(edge: GraphEdge) -> SliceEdge:
    return SliceEdge(source=edge.source, target=edge.target, type=edge.type.value)


def _render_trace(
    graph: CodeGraph,
    finding_path: list[str],
    *,
    max_hops: int = 8,
) -> str:
    parts: list[str] = []
    for idx, nid in enumerate(finding_path[:max_hops]):
        node = graph.get_node(nid)
        if node is None:
            parts.append(f"?{nid}")
            continue
        label = f"[{node.type.value}] {node.name}"
        if node.file_path:
            label += f" ({node.file_path}"
            if node.start_line:
                label += f":{node.start_line}"
            label += ")"
        parts.append(label)
    if len(finding_path) > max_hops:
        parts.append(f"… +{len(finding_path) - max_hops} more")
    return " → ".join(parts)


def _one_hop_neighbors(
    graph: CodeGraph,
    seed_ids: set[str],
) -> tuple[list[GraphNode], list[GraphEdge]]:
    """Return nodes+edges touching ``seed_ids`` via priority edge types."""
    neighbour_ids: set[str] = set(seed_ids)
    kept_edges: list[GraphEdge] = []
    for edge in graph.edges:
        if edge.type not in _PRIORITY_EDGE_TYPES:
            continue
        if edge.source in seed_ids:
            neighbour_ids.add(edge.target)
            kept_edges.append(edge)
        elif edge.target in seed_ids:
            neighbour_ids.add(edge.source)
            kept_edges.append(edge)
    nodes = [n for n in graph.nodes if n.id in neighbour_ids]
    edges: list[GraphEdge] = []
    seen: set[tuple[str, str, str]] = set()
    for edge in kept_edges:
        key = (edge.source, edge.target, edge.type.value)
        if key in seen:
            continue
        seen.add(key)
        edges.append(edge)
    nodes.sort(key=lambda n: (n.file_path or "", n.start_line or 0, n.id))
    edges.sort(key=lambda e: (e.source, e.target, e.type.value))
    return nodes, edges


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) <= limit:
        return text, False
    truncated = encoded[:limit].decode("utf-8", errors="ignore")
    marker = "\n# … truncated for budget …"
    return truncated + marker, True


def _snippet_for_function(
    graph: CodeGraph,
    node: GraphNode,
    repo: VirtualRepo,
    limit: int,
) -> SliceCode | None:
    body = function_body_text(graph, node, repo)
    if not body or not node.file_path:
        return None
    start = node.start_line or 1
    end = node.end_line or start
    text, truncated = _truncate(body, limit)
    return SliceCode(
        file=node.file_path,
        start_line=start,
        end_line=end,
        node_id=node.id,
        text=text,
        truncated=truncated,
    )


def _collect_seed_ids(finding: DetectedFinding) -> set[str]:
    seeds: set[str] = set()
    if finding.finding.source_node:
        seeds.add(finding.finding.source_node)
    if finding.finding.sink_node:
        seeds.add(finding.finding.sink_node)
    seeds.update(finding.finding.path)
    return {sid for sid in seeds if sid and not sid.startswith("file:")}


def build_slice(
    *,
    finding: DetectedFinding,
    graph: CodeGraph,
    repo: VirtualRepo,
    byte_budget: int = DEFAULT_BYTE_BUDGET,
) -> SubgraphSlice:
    """Produce a deterministic, byte-bounded evidence bundle for a finding."""
    seed_ids = _collect_seed_ids(finding)
    if seed_ids:
        nodes, edges = _one_hop_neighbors(graph, seed_ids)
    else:
        nodes, edges = [], []

    function_ids: list[str] = []
    ordered: list[GraphNode] = []

    def _order_priority(node: GraphNode) -> int:
        if node.id == finding.finding.source_node:
            return 0
        if node.id == finding.finding.sink_node:
            return 1
        if node.id in finding.finding.path:
            return 2
        return 3

    for node in sorted(nodes, key=_order_priority):
        if node.type == NodeType.FUNCTION and node.id not in function_ids:
            function_ids.append(node.id)
            ordered.append(node)

    remaining = byte_budget
    snippets: list[SliceCode] = []
    for node in ordered:
        if remaining <= 0:
            break
        limit = min(remaining, _MAX_SNIPPET_BYTES)
        snippet = _snippet_for_function(graph, node, repo, limit=limit)
        if snippet is None:
            continue
        snippets.append(snippet)
        remaining -= len(snippet.text.encode("utf-8", errors="replace"))

    total_bytes = sum(len(s.text.encode("utf-8", errors="replace")) for s in snippets)
    trace = _render_trace(graph, finding.finding.path)

    return SubgraphSlice(
        rule_id=finding.rule_id,
        rule_name=finding.spec.rule_name,
        category=finding.spec.category,
        severity=finding.spec.severity.value,
        description=finding.finding.description,
        trace=trace,
        missing_control=finding.spec.missing_control,
        nodes=[_node_to_slice(n) for n in nodes],
        edges=[_edge_to_slice(e) for e in edges],
        code_snippets=snippets,
        total_bytes=total_bytes,
    )


def render_slice_for_prompt(slice_: SubgraphSlice) -> str:
    """Serialize a slice into the compact text block the LLM prompt expects."""
    lines: list[str] = []
    lines.append(f"rule_id: {slice_.rule_id}")
    lines.append(f"rule_name: {slice_.rule_name}")
    lines.append(f"category: {slice_.category}")
    lines.append(f"severity: {slice_.severity}")
    lines.append(f"missing_control: {slice_.missing_control}")
    lines.append(f"description: {slice_.description}")
    lines.append(f"trace: {slice_.trace}")
    lines.append("")
    lines.append("## subgraph.nodes")
    for node in slice_.nodes:
        where = f"{node.file}:{node.start_line or 0}-{node.end_line or 0}" if node.file else ""
        lines.append(f"- {node.id} [{node.type}] {node.name} {where}".rstrip())
    lines.append("")
    lines.append("## subgraph.edges")
    for edge in slice_.edges:
        lines.append(f"- {edge.source} --{edge.type}--> {edge.target}")
    lines.append("")
    lines.append("## code_snippets")
    for snippet in slice_.code_snippets:
        header = f"### {snippet.file}:{snippet.start_line}-{snippet.end_line}"
        if snippet.truncated:
            header += "  (truncated)"
        lines.append(header)
        lines.append("```")
        lines.append(snippet.text)
        lines.append("```")
    return "\n".join(lines)


__all__ = [
    "DEFAULT_BYTE_BUDGET",
    "SliceCode",
    "SliceEdge",
    "SliceNode",
    "SubgraphSlice",
    "build_slice",
    "render_slice_for_prompt",
]
