"""Finalize per-file graph blobs with AST + regex cross-file ``CALLS`` edges."""

from __future__ import annotations

from services.mcp_security.graph_review.indexer.cross_file import (
    add_cross_file_call_edges,
)
from services.mcp_security.graph_review.indexer.py_ast_indexer import PyAstPending
from services.mcp_security.graph_review.indexer.virtual_repo import VirtualRepo
from services.mcp_security.graph_review.schema import (
    CodeGraph,
    EdgeType,
    GraphEdge,
    NodeType,
)


def _fn_index(blobs: list[CodeGraph]) -> dict[tuple[str, str], list[str]]:
    out: dict[tuple[str, str], list[str]] = {}
    for graph in blobs:
        for node in graph.nodes:
            if node.type != NodeType.FUNCTION:
                continue
            fp = (node.file_path or "").replace("\\", "/")
            if not fp:
                continue
            out.setdefault((fp, node.name), []).append(node.id)
    return out


def _edge_exists_anywhere(
    blobs: list[CodeGraph],
    src: str,
    tgt: str,
) -> bool:
    for graph in blobs:
        for edge in graph.edges:
            if edge.source == src and edge.target == tgt and edge.type == EdgeType.CALLS:
                return True
    return False


def finalize_python_ast_calls(
    *,
    blobs: list[CodeGraph],
    pending: list[PyAstPending],
) -> None:
    idx = _fn_index(blobs)
    blob_by_src: dict[str, CodeGraph] = {}
    for graph in blobs:
        for node in graph.nodes:
            if node.type == NodeType.FUNCTION:
                blob_by_src[node.id] = graph

    for entry in pending:
        for caller_id, trel, sym in entry.calls:
            targets = idx.get((trel, sym), [])
            if len(targets) != 1:
                continue
            tgt = targets[0]
            graph = blob_by_src.get(caller_id)
            if graph is None:
                continue
            if not _edge_exists_anywhere(blobs, caller_id, tgt):
                graph.edges.append(
                    GraphEdge(
                        source=caller_id,
                        target=tgt,
                        type=EdgeType.CALLS,
                        source_analysis="indexer:py:ast:cross_file",
                    )
                )


def finalize_project_graph(
    *,
    repo: VirtualRepo,
    blobs: list[CodeGraph],
    py_ast_pending: list[PyAstPending] | None,
) -> None:
    if py_ast_pending:
        finalize_python_ast_calls(blobs=blobs, pending=py_ast_pending)
    add_cross_file_call_edges(blobs=blobs, repo=repo)
