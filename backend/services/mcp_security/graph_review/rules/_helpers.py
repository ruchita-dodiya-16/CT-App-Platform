"""Shared helpers for graph-based detection rules.

Kept deliberately small and pure so rules can compose them cheaply. All
functions operate on the merged, finalized :class:`CodeGraph` plus a
:class:`VirtualRepo` for body-text inspection.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from services.mcp_security.graph_review.indexer.virtual_repo import VirtualRepo
from services.mcp_security.graph_review.schema import (
    CodeGraph,
    EdgeType,
    GraphEdge,
    GraphNode,
    NodeType,
)


@dataclass(frozen=True)
class Location:
    """Posix-relative location for a finding's ``where`` field."""

    file: str
    start: int
    end: int

    @property
    def where(self) -> str:
        return f"{self.file}:{self.start}-{self.end}"


def node_location(node: GraphNode | None) -> Location | None:
    if node is None or not node.file_path:
        return None
    start = node.start_line or 1
    end = node.end_line or start
    return Location(file=node.file_path, start=start, end=end)


def endpoint_nodes(graph: CodeGraph) -> list[GraphNode]:
    return [n for n in graph.nodes if n.type == NodeType.ENDPOINT]


def function_nodes(graph: CodeGraph) -> list[GraphNode]:
    return [n for n in graph.nodes if n.type == NodeType.FUNCTION]


def parameter_nodes(graph: CodeGraph) -> list[GraphNode]:
    return [n for n in graph.nodes if n.type == NodeType.PARAMETER]


def http_method(endpoint: GraphNode) -> str:
    return (endpoint.properties or {}).get("http_method", "").upper()


def route_path(endpoint: GraphNode) -> str:
    return (endpoint.properties or {}).get("route", "")


def handlers_for_endpoint(
    graph: CodeGraph,
    endpoint: GraphNode,
) -> list[GraphNode]:
    """Functions called directly from an endpoint node."""
    out: list[GraphNode] = []
    for edge in graph.get_edges_from(endpoint.id):
        if edge.type != EdgeType.CALLS:
            continue
        tgt = graph.get_node(edge.target)
        if tgt and tgt.type == NodeType.FUNCTION:
            out.append(tgt)
    return out


def endpoint_for_handler(
    graph: CodeGraph,
    handler: GraphNode,
) -> GraphNode | None:
    for edge in graph.get_edges_to(handler.id):
        if edge.type != EdgeType.CALLS:
            continue
        src = graph.get_node(edge.source)
        if src and src.type == NodeType.ENDPOINT:
            return src
    return None


def reachable_functions(
    graph: CodeGraph,
    start: GraphNode,
    max_depth: int = 5,
) -> list[GraphNode]:
    """BFS over ``CALLS`` + ``FLOWS_TO`` edges starting from a function."""
    seen: set[str] = {start.id}
    order: list[GraphNode] = [start]
    queue: list[tuple[GraphNode, int]] = [(start, 0)]
    while queue:
        cur, depth = queue.pop(0)
        if depth >= max_depth:
            continue
        for edge in graph.get_edges_from(cur.id):
            if edge.type not in (EdgeType.CALLS, EdgeType.FLOWS_TO):
                continue
            tgt = graph.get_node(edge.target)
            if tgt and tgt.type == NodeType.FUNCTION and tgt.id not in seen:
                seen.add(tgt.id)
                order.append(tgt)
                queue.append((tgt, depth + 1))
    return order


def path_touches_type(
    graph: CodeGraph,
    node_ids: list[str],
    node_type: NodeType,
) -> bool:
    for nid in node_ids:
        node = graph.get_node(nid)
        if node and node.type == node_type:
            return True
    return False


def handler_is_guarded(graph: CodeGraph, handler: GraphNode) -> bool:
    """True if any ``AUTH_CHECK`` node guards the handler (direct or 1 hop)."""
    for edge in graph.get_edges_to(handler.id):
        if edge.type == EdgeType.GUARDS:
            src = graph.get_node(edge.source)
            if src and src.type == NodeType.AUTH_CHECK:
                return True
    for edge in graph.get_edges_from(handler.id):
        if edge.type != EdgeType.CALLS:
            continue
        tgt = graph.get_node(edge.target)
        if tgt and tgt.type == NodeType.AUTH_CHECK:
            return True
    return False


def handler_is_sanitized_on_path(
    graph: CodeGraph,
    path_ids: list[str],
) -> bool:
    """Any sanitizer touches any node on the path?"""
    for nid in path_ids:
        for edge in graph.get_edges_to(nid):
            if edge.type == EdgeType.SANITIZES:
                src = graph.get_node(edge.source)
                if src and src.type == NodeType.SANITIZER:
                    return True
        for edge in graph.get_edges_from(nid):
            if edge.type != EdgeType.CALLS:
                continue
            tgt = graph.get_node(edge.target)
            if tgt and tgt.type == NodeType.SANITIZER:
                return True
    return False


def tainted_paths_to(
    graph: CodeGraph,
    *,
    sink_type: NodeType,
    sink_filter=None,
    max_depth: int = 8,
) -> list[tuple[GraphNode, GraphNode, list[str]]]:
    """Parameter nodes that flow to a given sink type.

    Returns a list of ``(parameter_node, sink_node, node_ids_in_between)``.
    """
    params = [p for p in parameter_nodes(graph) if (p.properties or {}).get("source") == "http"]
    out: list[tuple[GraphNode, GraphNode, list[str]]] = []
    for param in params:
        for sink in graph.get_nodes_by_type(sink_type):
            if sink_filter and not sink_filter(sink):
                continue
            paths = graph.find_paths(param.id, sink.id, max_depth=max_depth)
            for p in paths:
                out.append((param, sink, p))
    return out


def function_body_text(
    graph: CodeGraph,
    function: GraphNode,
    repo: VirtualRepo,
) -> str:
    """Best-effort source slice for a function from the VirtualRepo.

    Falls back to the entire file when ``start_line`` / ``end_line`` are
    missing (which only happens for regex-indexed Python functions).
    """
    if not function.file_path or not repo.exists(function.file_path):
        return ""
    text = repo.read(function.file_path)
    if not function.start_line:
        return text
    lines = text.splitlines()
    start = max(function.start_line - 1, 0)
    end = function.end_line or len(lines)
    end = max(end, start + 1)
    return "\n".join(lines[start:end])


def file_text(repo: VirtualRepo, rel: str) -> str:
    if not repo.exists(rel):
        return ""
    return repo.read(rel)


def edge_matches(
    graph: CodeGraph,
    src_id: str,
    tgt_id: str,
    edge_type: EdgeType,
) -> GraphEdge | None:
    for edge in graph.edges:
        if edge.source == src_id and edge.target == tgt_id and edge.type == edge_type:
            return edge
    return None


_SQL_VERBS = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE|WHERE|FROM)\b", re.I)


def looks_like_sql(text: str) -> bool:
    return bool(_SQL_VERBS.search(text))
