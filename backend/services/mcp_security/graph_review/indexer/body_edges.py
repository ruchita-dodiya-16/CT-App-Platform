"""Emit SQL / HTTP / log / sanitizer / auth call edges from a Python function body.

Direct port of ``ct-mcp-latest/src/graph/body_edges.py`` with ``store.py``
removed from the import graph.
"""

from __future__ import annotations

from services.mcp_security.graph_review.indexer.patterns import (
    _RE_AUTH_CALL,
    _RE_CONN_EXEC,
    _RE_CONN_EXEC_FSTRING,
    _RE_LOGGER_CALL,
    _RE_REQUESTS_CALL,
    _RE_SANITIZER_CALL,
    _RE_UNSAFE_HELPER_CALL,
    is_sensitive_log_arg,
)
from services.mcp_security.graph_review.schema import (
    EdgeType,
    GraphEdge,
    GraphNode,
    NodeType,
    SensitivityLevel,
    TrustZone,
)


def emit_python_body_edges(
    *,
    fn_id: str,
    body: str,
    prefix: str,
    rel: str,
    nodes: list[GraphNode],
    edges: list[GraphEdge],
    db_store_id: str,
    db_added_ref: list[bool],
) -> None:
    """Mutate ``nodes`` / ``edges`` (append-only) with body-derived edges."""
    add_node = nodes.append
    add_edge = edges.append

    def _edge_exists(src: str, tgt: str, et: EdgeType) -> bool:
        return any(edge.source == src and edge.target == tgt and edge.type == et for edge in edges)

    if _RE_CONN_EXEC.search(body) or _RE_UNSAFE_HELPER_CALL.search(body):
        has_fstring = (
            bool(_RE_CONN_EXEC_FSTRING.search(body))
            or "WHERE name LIKE '%" in body
            or any(hint in body for hint in ("_unsafe(", "_like_unsafe(", "_raw_sql("))
        )
        if not db_added_ref[0]:
            add_node(
                GraphNode(
                    id=db_store_id,
                    type=NodeType.DATA_STORE,
                    name="sqlite:_connection",
                    qualified_name=f"{rel}::sqlite_connection",
                    trust_zone=TrustZone.DATA_LAYER,
                    file_path=rel,
                    language="python",
                    properties={
                        "query_type": "fstring_sql" if has_fstring else "parameterized",
                        "is_parameterized": "false" if has_fstring else "true",
                    },
                )
            )
            db_added_ref[0] = True
        else:
            existing = next(node for node in nodes if node.id == db_store_id)
            if has_fstring:
                existing.properties["query_type"] = "fstring_sql"
                existing.properties["is_parameterized"] = "false"

        if not _edge_exists(fn_id, db_store_id, EdgeType.QUERIES):
            add_edge(
                GraphEdge(
                    source=fn_id,
                    target=db_store_id,
                    type=EdgeType.QUERIES,
                    source_analysis="indexer:py",
                    properties={"has_fstring": str(has_fstring)},
                )
            )

    if _RE_REQUESTS_CALL.search(body):
        ext_id = f"{prefix}:ext:requests"
        if not any(node.id == ext_id for node in nodes):
            add_node(
                GraphNode(
                    id=ext_id,
                    type=NodeType.EXTERNAL_CALL,
                    name="requests.*",
                    qualified_name=f"{rel}::requests",
                    trust_zone=TrustZone.EXTERNAL,
                    file_path=rel,
                    language="python",
                    properties={"library": "requests"},
                )
            )
        if not _edge_exists(fn_id, ext_id, EdgeType.EXTERNAL_REQUEST):
            add_edge(
                GraphEdge(
                    source=fn_id,
                    target=ext_id,
                    type=EdgeType.EXTERNAL_REQUEST,
                    source_analysis="indexer:py",
                )
            )

    sensitive_log = False
    for match in _RE_LOGGER_CALL.finditer(body):
        if is_sensitive_log_arg(match.group("rest") or ""):
            sensitive_log = True
            break
    if sensitive_log:
        log_id = f"{prefix}:log:sink"
        if not any(node.id == log_id for node in nodes):
            add_node(
                GraphNode(
                    id=log_id,
                    type=NodeType.LOG_SINK,
                    name="logger",
                    qualified_name=f"{rel}::logger",
                    trust_zone=TrustZone.INTERNAL,
                    sensitivity=SensitivityLevel.PII,
                    file_path=rel,
                    language="python",
                    properties={"library": "logging"},
                )
            )
        if not _edge_exists(fn_id, log_id, EdgeType.WRITES):
            add_edge(
                GraphEdge(
                    source=fn_id,
                    target=log_id,
                    type=EdgeType.WRITES,
                    source_analysis="indexer:py",
                )
            )

    for match in _RE_SANITIZER_CALL.finditer(body):
        callee = match.group("name")
        san_id = f"{prefix}:fn:{callee}"
        if not any(node.id == san_id for node in nodes):
            add_node(
                GraphNode(
                    id=san_id,
                    type=NodeType.SANITIZER,
                    name=callee,
                    qualified_name=f"{rel}::{callee}",
                    trust_zone=TrustZone.INTERNAL,
                    file_path=rel,
                    language="python",
                    properties={"action": "validate"},
                )
            )
        if not _edge_exists(fn_id, san_id, EdgeType.CALLS):
            add_edge(
                GraphEdge(
                    source=fn_id,
                    target=san_id,
                    type=EdgeType.CALLS,
                    source_analysis="indexer:py",
                )
            )
        if not _edge_exists(san_id, fn_id, EdgeType.SANITIZES):
            add_edge(
                GraphEdge(
                    source=san_id,
                    target=fn_id,
                    type=EdgeType.SANITIZES,
                    source_analysis="indexer:py",
                )
            )

    for match in _RE_AUTH_CALL.finditer(body):
        callee = match.group("name")
        auth_id = f"{prefix}:fn:{callee}"
        if not any(node.id == auth_id for node in nodes):
            add_node(
                GraphNode(
                    id=auth_id,
                    type=NodeType.AUTH_CHECK,
                    name=callee,
                    qualified_name=f"{rel}::{callee}",
                    trust_zone=TrustZone.INTERNAL,
                    file_path=rel,
                    language="python",
                    properties={"action": "authz"},
                )
            )
        if not _edge_exists(fn_id, auth_id, EdgeType.CALLS):
            add_edge(
                GraphEdge(
                    source=fn_id,
                    target=auth_id,
                    type=EdgeType.CALLS,
                    source_analysis="indexer:py",
                )
            )
        if not _edge_exists(auth_id, fn_id, EdgeType.GUARDS):
            add_edge(
                GraphEdge(
                    source=auth_id,
                    target=fn_id,
                    type=EdgeType.GUARDS,
                    source_analysis="indexer:py",
                )
            )

    for match in _RE_UNSAFE_HELPER_CALL.finditer(body):
        callee = match.group("name")
        callee_id = f"{prefix}:fn:{callee}"
        if any(node.id == callee_id for node in nodes) and not _edge_exists(fn_id, callee_id, EdgeType.CALLS):
            add_edge(
                GraphEdge(
                    source=fn_id,
                    target=callee_id,
                    type=EdgeType.CALLS,
                    source_analysis="indexer:py",
                )
            )
