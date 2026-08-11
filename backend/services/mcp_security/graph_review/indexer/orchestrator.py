"""Top-level entry point for indexing a :class:`VirtualRepo`.

Produces a list of per-file :class:`CodeGraph` blobs with cross-file edges
already finalised, plus a merged in-memory graph used by downstream detection
rules and subgraph slicing.
"""

from __future__ import annotations

from dataclasses import dataclass

from services.mcp_security.graph_review.indexer.js_ts_indexer import (
    index_javascript_file,
    index_typescript_file,
)
from services.mcp_security.graph_review.indexer.project_link import (
    finalize_project_graph,
)
from services.mcp_security.graph_review.indexer.py_ast_indexer import (
    PyAstPending,
    index_python_file_ast,
)
from services.mcp_security.graph_review.indexer.virtual_repo import VirtualRepo
from services.mcp_security.graph_review.schema import (
    SCHEMA_VERSION,
    CodeGraph,
    FileBlob,
)

_PY_SUFFIXES: tuple[str, ...] = (".py",)
_JS_SUFFIXES: tuple[str, ...] = (".js", ".mjs", ".cjs")
_TS_SUFFIXES: tuple[str, ...] = (".ts", ".tsx")


@dataclass
class IndexResult:
    """Both the per-file blobs and a single merged graph.

    ``merged`` is a deduped, fully-linked graph suitable for running detection
    rules; ``blobs`` are kept because the cross-file edges are written in
    place per-blob for provenance and testing.
    """

    blobs: list[CodeGraph]
    merged: CodeGraph


def _merge_blobs(blobs: list[CodeGraph]) -> CodeGraph:
    seen_nodes: set[str] = set()
    merged_nodes = []
    merged_edges = []
    for graph in blobs:
        for node in graph.nodes:
            if node.id in seen_nodes:
                continue
            seen_nodes.add(node.id)
            merged_nodes.append(node)
        merged_edges.extend(graph.edges)
    return CodeGraph(
        schema_version=SCHEMA_VERSION,
        nodes=merged_nodes,
        edges=merged_edges,
    )


def index_virtual_repo(
    *,
    repo: VirtualRepo,
    repo_id: str = "mcp",
) -> IndexResult:
    """Index every supported file in ``repo`` and return blobs + merged graph."""
    known = repo.relpaths()
    blobs: list[CodeGraph] = []
    py_pending: list[PyAstPending] = []

    for rel in repo.by_suffix(_PY_SUFFIXES):
        try:
            graph, pending = index_python_file_ast(
                repo=repo,
                rel=rel,
                repo_id=repo_id,
                known=known,
            )
            blobs.append(graph)
            py_pending.append(pending)
        except Exception as exc:  # noqa: BLE001 - parser-layer errors
            blobs.append(
                CodeGraph(
                    repo_id=repo_id,
                    file=FileBlob(
                        path=rel,
                        language="python",
                        parse_status=f"error:{exc!r}"[:120],
                    ),
                    nodes=[],
                    edges=[],
                )
            )

    for rel in repo.by_suffix(_JS_SUFFIXES):
        try:
            blobs.append(
                index_javascript_file(
                    repo=repo,
                    rel=rel,
                    repo_id=repo_id,
                    known_relpaths=known,
                )
            )
        except Exception as exc:  # noqa: BLE001
            blobs.append(
                CodeGraph(
                    repo_id=repo_id,
                    file=FileBlob(
                        path=rel,
                        language="javascript",
                        parse_status=f"error:{exc!r}"[:120],
                    ),
                    nodes=[],
                    edges=[],
                )
            )

    for rel in repo.by_suffix(_TS_SUFFIXES):
        try:
            blobs.append(
                index_typescript_file(
                    repo=repo,
                    rel=rel,
                    repo_id=repo_id,
                    known_relpaths=known,
                )
            )
        except Exception as exc:  # noqa: BLE001
            blobs.append(
                CodeGraph(
                    repo_id=repo_id,
                    file=FileBlob(
                        path=rel,
                        language="typescript",
                        parse_status=f"error:{exc!r}"[:120],
                    ),
                    nodes=[],
                    edges=[],
                )
            )

    finalize_project_graph(
        repo=repo,
        blobs=blobs,
        py_ast_pending=py_pending,
    )
    merged = _merge_blobs(blobs)
    return IndexResult(blobs=blobs, merged=merged)
