"""Tests for services.mcp_security.graph_review.rules._helpers.

Exercises every public helper function including branches that were not
previously covered: None-guard returns, BFS depth limits, sanitizer
detection paths, VirtualRepo reads, edge matching, and SQL pattern
detection.
"""

from __future__ import annotations

import pytest

from services.mcp_security.graph_review.indexer.virtual_repo import VirtualRepo
from services.mcp_security.graph_review.rules._helpers import (
    Location,
    edge_matches,
    endpoint_for_handler,
    endpoint_nodes,
    file_text,
    function_body_text,
    function_nodes,
    handler_is_guarded,
    handler_is_sanitized_on_path,
    handlers_for_endpoint,
    http_method,
    looks_like_sql,
    node_location,
    parameter_nodes,
    path_touches_type,
    reachable_functions,
    route_path,
    tainted_paths_to,
)
from services.mcp_security.graph_review.schema import (
    CodeGraph,
    EdgeType,
    GraphEdge,
    GraphNode,
    NodeType,
)

# ---------------------------------------------------------------------------
# Helpers to build minimal graphs
# ---------------------------------------------------------------------------


def _node(nid: str, ntype: NodeType, **kwargs) -> GraphNode:
    return GraphNode(id=nid, type=ntype, name=nid, **kwargs)


def _edge(src: str, tgt: str, etype: EdgeType) -> GraphEdge:
    return GraphEdge(source=src, target=tgt, type=etype)


def _graph(nodes: list[GraphNode], edges: list[GraphEdge]) -> CodeGraph:
    return CodeGraph(nodes=nodes, edges=edges, schema_version="2")


# ---------------------------------------------------------------------------
# Location / node_location
# ---------------------------------------------------------------------------


class TestLocation:
    def test_where_format(self):
        loc = Location(file="src/a.py", start=10, end=20)
        assert loc.where == "src/a.py:10-20"


class TestNodeLocation:
    def test_returns_none_for_none_node(self):
        assert node_location(None) is None

    def test_returns_none_when_no_file_path(self):
        n = _node("n1", NodeType.FUNCTION)
        assert node_location(n) is None

    def test_uses_start_line_and_end_line(self):
        n = _node("n1", NodeType.FUNCTION, file_path="src/a.py", start_line=5, end_line=15)
        loc = node_location(n)
        assert loc is not None
        assert loc.file == "src/a.py"
        assert loc.start == 5
        assert loc.end == 15

    def test_defaults_start_to_1_when_none(self):
        n = _node("n1", NodeType.FUNCTION, file_path="src/a.py")
        loc = node_location(n)
        assert loc.start == 1
        assert loc.end == 1  # end defaults to start

    def test_end_defaults_to_start(self):
        n = _node("n1", NodeType.FUNCTION, file_path="src/a.py", start_line=7)
        loc = node_location(n)
        assert loc.end == 7


# ---------------------------------------------------------------------------
# endpoint_nodes / function_nodes / parameter_nodes
# ---------------------------------------------------------------------------


class TestNodeFilters:
    def setup_method(self):
        self.graph = _graph(
            nodes=[
                _node("e1", NodeType.ENDPOINT),
                _node("f1", NodeType.FUNCTION),
                _node("p1", NodeType.PARAMETER),
                _node("d1", NodeType.DATA_STORE),
            ],
            edges=[],
        )

    def test_endpoint_nodes(self):
        assert [n.id for n in endpoint_nodes(self.graph)] == ["e1"]

    def test_function_nodes(self):
        assert [n.id for n in function_nodes(self.graph)] == ["f1"]

    def test_parameter_nodes(self):
        assert [n.id for n in parameter_nodes(self.graph)] == ["p1"]


# ---------------------------------------------------------------------------
# http_method / route_path
# ---------------------------------------------------------------------------


class TestEndpointProperties:
    def test_http_method_uppercase(self):
        n = _node("e1", NodeType.ENDPOINT, properties={"http_method": "get"})
        assert http_method(n) == "GET"

    def test_http_method_no_properties(self):
        n = _node("e1", NodeType.ENDPOINT)
        assert http_method(n) == ""

    def test_route_path(self):
        n = _node("e1", NodeType.ENDPOINT, properties={"route": "/users/{id}"})
        assert route_path(n) == "/users/{id}"

    def test_route_path_no_properties(self):
        n = _node("e1", NodeType.ENDPOINT)
        assert route_path(n) == ""


# ---------------------------------------------------------------------------
# handlers_for_endpoint
# ---------------------------------------------------------------------------


class TestHandlersForEndpoint:
    def test_returns_handler_functions(self):
        e = _node("e1", NodeType.ENDPOINT)
        f = _node("f1", NodeType.FUNCTION)
        g = _graph([e, f], [_edge("e1", "f1", EdgeType.CALLS)])
        result = handlers_for_endpoint(g, e)
        assert len(result) == 1
        assert result[0].id == "f1"

    def test_ignores_non_calls_edges(self):
        e = _node("e1", NodeType.ENDPOINT)
        f = _node("f1", NodeType.FUNCTION)
        g = _graph([e, f], [_edge("e1", "f1", EdgeType.FLOWS_TO)])
        assert handlers_for_endpoint(g, e) == []

    def test_ignores_non_function_targets(self):
        e = _node("e1", NodeType.ENDPOINT)
        d = _node("d1", NodeType.DATA_STORE)
        g = _graph([e, d], [_edge("e1", "d1", EdgeType.CALLS)])
        assert handlers_for_endpoint(g, e) == []


# ---------------------------------------------------------------------------
# endpoint_for_handler
# ---------------------------------------------------------------------------


class TestEndpointForHandler:
    def test_returns_source_endpoint(self):
        e = _node("e1", NodeType.ENDPOINT)
        f = _node("f1", NodeType.FUNCTION)
        g = _graph([e, f], [_edge("e1", "f1", EdgeType.CALLS)])
        result = endpoint_for_handler(g, f)
        assert result is not None
        assert result.id == "e1"

    def test_returns_none_when_no_endpoint_source(self):
        f = _node("f1", NodeType.FUNCTION)
        f2 = _node("f2", NodeType.FUNCTION)
        g = _graph([f, f2], [_edge("f2", "f1", EdgeType.CALLS)])
        assert endpoint_for_handler(g, f) is None

    def test_returns_none_when_edge_is_not_calls(self):
        e = _node("e1", NodeType.ENDPOINT)
        f = _node("f1", NodeType.FUNCTION)
        g = _graph([e, f], [_edge("e1", "f1", EdgeType.GUARDS)])
        assert endpoint_for_handler(g, f) is None


# ---------------------------------------------------------------------------
# reachable_functions
# ---------------------------------------------------------------------------


class TestReachableFunctions:
    def test_single_node_returns_itself(self):
        f = _node("f1", NodeType.FUNCTION)
        g = _graph([f], [])
        result = reachable_functions(g, f)
        assert [n.id for n in result] == ["f1"]

    def test_bfs_traversal_via_calls(self):
        f1 = _node("f1", NodeType.FUNCTION)
        f2 = _node("f2", NodeType.FUNCTION)
        f3 = _node("f3", NodeType.FUNCTION)
        g = _graph([f1, f2, f3], [_edge("f1", "f2", EdgeType.CALLS), _edge("f2", "f3", EdgeType.CALLS)])
        result = reachable_functions(g, f1)
        assert {n.id for n in result} == {"f1", "f2", "f3"}

    def test_bfs_traversal_via_flows_to(self):
        f1 = _node("f1", NodeType.FUNCTION)
        f2 = _node("f2", NodeType.FUNCTION)
        g = _graph([f1, f2], [_edge("f1", "f2", EdgeType.FLOWS_TO)])
        result = reachable_functions(g, f1)
        assert {n.id for n in result} == {"f1", "f2"}

    def test_depth_limit_respected(self):
        # Build chain f1 -> f2 -> f3 -> f4 with max_depth=1
        f1 = _node("f1", NodeType.FUNCTION)
        f2 = _node("f2", NodeType.FUNCTION)
        f3 = _node("f3", NodeType.FUNCTION)
        g = _graph(
            [f1, f2, f3],
            [
                _edge("f1", "f2", EdgeType.CALLS),
                _edge("f2", "f3", EdgeType.CALLS),
            ],
        )
        result = reachable_functions(g, f1, max_depth=1)
        # f3 requires depth 2, so it should be excluded
        ids = {n.id for n in result}
        assert "f3" not in ids

    def test_does_not_visit_non_function_nodes(self):
        f1 = _node("f1", NodeType.FUNCTION)
        d1 = _node("d1", NodeType.DATA_STORE)
        g = _graph([f1, d1], [_edge("f1", "d1", EdgeType.CALLS)])
        result = reachable_functions(g, f1)
        assert [n.id for n in result] == ["f1"]

    def test_no_cycles(self):
        f1 = _node("f1", NodeType.FUNCTION)
        f2 = _node("f2", NodeType.FUNCTION)
        g = _graph(
            [f1, f2],
            [
                _edge("f1", "f2", EdgeType.CALLS),
                _edge("f2", "f1", EdgeType.CALLS),  # cycle
            ],
        )
        result = reachable_functions(g, f1)
        assert len(result) == 2  # each node visited once


# ---------------------------------------------------------------------------
# path_touches_type
# ---------------------------------------------------------------------------


class TestPathTouchesType:
    def test_returns_true_when_type_on_path(self):
        a = _node("a", NodeType.DATA_STORE)
        g = _graph([a], [])
        assert path_touches_type(g, ["a"], NodeType.DATA_STORE) is True

    def test_returns_false_when_type_not_on_path(self):
        a = _node("a", NodeType.FUNCTION)
        g = _graph([a], [])
        assert path_touches_type(g, ["a"], NodeType.DATA_STORE) is False

    def test_returns_false_on_empty_path(self):
        g = _graph([], [])
        assert path_touches_type(g, [], NodeType.DATA_STORE) is False

    def test_returns_false_for_unknown_node_id(self):
        g = _graph([], [])
        assert path_touches_type(g, ["nonexistent"], NodeType.DATA_STORE) is False


# ---------------------------------------------------------------------------
# handler_is_guarded
# ---------------------------------------------------------------------------


class TestHandlerIsGuarded:
    def test_guarded_via_guards_edge(self):
        auth = _node("a1", NodeType.AUTH_CHECK)
        handler = _node("f1", NodeType.FUNCTION)
        g = _graph([auth, handler], [_edge("a1", "f1", EdgeType.GUARDS)])
        assert handler_is_guarded(g, handler) is True

    def test_guarded_via_calls_to_auth_check(self):
        auth = _node("a1", NodeType.AUTH_CHECK)
        handler = _node("f1", NodeType.FUNCTION)
        g = _graph([auth, handler], [_edge("f1", "a1", EdgeType.CALLS)])
        assert handler_is_guarded(g, handler) is True

    def test_not_guarded_when_no_auth_edges(self):
        handler = _node("f1", NodeType.FUNCTION)
        other = _node("f2", NodeType.FUNCTION)
        g = _graph([handler, other], [_edge("f2", "f1", EdgeType.CALLS)])
        assert handler_is_guarded(g, handler) is False

    def test_guards_edge_from_non_auth_node_not_counted(self):
        fn = _node("f2", NodeType.FUNCTION)
        handler = _node("f1", NodeType.FUNCTION)
        g = _graph([fn, handler], [_edge("f2", "f1", EdgeType.GUARDS)])
        assert handler_is_guarded(g, handler) is False


# ---------------------------------------------------------------------------
# handler_is_sanitized_on_path
# ---------------------------------------------------------------------------


class TestHandlerIsSanitizedOnPath:
    def test_sanitized_via_sanitizes_edge(self):
        san = _node("s1", NodeType.SANITIZER)
        fn = _node("f1", NodeType.FUNCTION)
        g = _graph([san, fn], [_edge("s1", "f1", EdgeType.SANITIZES)])
        assert handler_is_sanitized_on_path(g, ["f1"]) is True

    def test_sanitized_via_calls_sanitizer(self):
        san = _node("s1", NodeType.SANITIZER)
        fn = _node("f1", NodeType.FUNCTION)
        g = _graph([san, fn], [_edge("f1", "s1", EdgeType.CALLS)])
        assert handler_is_sanitized_on_path(g, ["f1"]) is True

    def test_not_sanitized_when_no_sanitizer(self):
        fn = _node("f1", NodeType.FUNCTION)
        g = _graph([fn], [])
        assert handler_is_sanitized_on_path(g, ["f1"]) is False

    def test_empty_path_returns_false(self):
        g = _graph([], [])
        assert handler_is_sanitized_on_path(g, []) is False

    def test_calls_edge_to_non_sanitizer_not_counted(self):
        fn = _node("f1", NodeType.FUNCTION)
        fn2 = _node("f2", NodeType.FUNCTION)
        g = _graph([fn, fn2], [_edge("f1", "f2", EdgeType.CALLS)])
        assert handler_is_sanitized_on_path(g, ["f1"]) is False


# ---------------------------------------------------------------------------
# function_body_text
# ---------------------------------------------------------------------------


class TestFunctionBodyText:
    def test_returns_empty_when_no_file_path(self):
        fn = _node("f1", NodeType.FUNCTION)
        repo = VirtualRepo(files={})
        assert function_body_text(_graph([fn], []), fn, repo) == ""

    def test_returns_empty_when_file_not_in_repo(self):
        fn = _node("f1", NodeType.FUNCTION, file_path="src/a.py", start_line=1, end_line=5)
        repo = VirtualRepo(files={})
        assert function_body_text(_graph([fn], []), fn, repo) == ""

    def test_returns_full_text_when_no_start_line(self):
        fn = _node("f1", NodeType.FUNCTION, file_path="src/a.py")
        repo = VirtualRepo(files={"src/a.py": "line1\nline2\nline3"})
        result = function_body_text(_graph([fn], []), fn, repo)
        assert result == "line1\nline2\nline3"

    def test_extracts_line_slice(self):
        code = "line1\nline2\nline3\nline4\nline5"
        fn = _node("f1", NodeType.FUNCTION, file_path="src/a.py", start_line=2, end_line=4)
        repo = VirtualRepo(files={"src/a.py": code})
        result = function_body_text(_graph([fn], []), fn, repo)
        assert "line2" in result
        assert "line3" in result
        assert "line4" in result

    def test_end_line_defaults_to_start_line_plus_1_when_missing(self):
        code = "a\nb\nc"
        fn = _node("f1", NodeType.FUNCTION, file_path="src/a.py", start_line=2)
        repo = VirtualRepo(files={"src/a.py": code})
        result = function_body_text(_graph([fn], []), fn, repo)
        assert result  # just not empty


# ---------------------------------------------------------------------------
# file_text
# ---------------------------------------------------------------------------


class TestFileText:
    def test_returns_content_for_existing_file(self):
        repo = VirtualRepo(files={"src/a.py": "hello"})
        assert file_text(repo, "src/a.py") == "hello"

    def test_returns_empty_for_nonexistent_file(self):
        repo = VirtualRepo(files={})
        assert file_text(repo, "src/nonexistent.py") == ""


# ---------------------------------------------------------------------------
# edge_matches
# ---------------------------------------------------------------------------


class TestEdgeMatches:
    def test_returns_edge_when_match(self):
        f1 = _node("f1", NodeType.FUNCTION)
        f2 = _node("f2", NodeType.FUNCTION)
        e = _edge("f1", "f2", EdgeType.CALLS)
        g = _graph([f1, f2], [e])
        result = edge_matches(g, "f1", "f2", EdgeType.CALLS)
        assert result is not None
        assert result.source == "f1"
        assert result.target == "f2"

    def test_returns_none_when_wrong_type(self):
        f1 = _node("f1", NodeType.FUNCTION)
        f2 = _node("f2", NodeType.FUNCTION)
        e = _edge("f1", "f2", EdgeType.CALLS)
        g = _graph([f1, f2], [e])
        assert edge_matches(g, "f1", "f2", EdgeType.FLOWS_TO) is None

    def test_returns_none_when_no_edges(self):
        f1 = _node("f1", NodeType.FUNCTION)
        g = _graph([f1], [])
        assert edge_matches(g, "f1", "f2", EdgeType.CALLS) is None

    def test_returns_none_when_source_mismatch(self):
        f1 = _node("f1", NodeType.FUNCTION)
        f2 = _node("f2", NodeType.FUNCTION)
        e = _edge("f1", "f2", EdgeType.CALLS)
        g = _graph([f1, f2], [e])
        assert edge_matches(g, "f3", "f2", EdgeType.CALLS) is None


# ---------------------------------------------------------------------------
# looks_like_sql
# ---------------------------------------------------------------------------


class TestLooksLikeSql:
    def test_detects_select(self):
        assert looks_like_sql("SELECT * FROM users WHERE id=1") is True

    def test_detects_insert(self):
        assert looks_like_sql("INSERT INTO users VALUES (1)") is True

    def test_detects_update(self):
        assert looks_like_sql("UPDATE users SET name='x'") is True

    def test_detects_delete(self):
        assert looks_like_sql("DELETE FROM users") is True

    def test_detects_where_alone(self):
        assert looks_like_sql('query += " WHERE id=" + user_id') is True

    def test_returns_false_for_non_sql(self):
        assert looks_like_sql("return render_template('index.html')") is False

    def test_case_insensitive(self):
        assert looks_like_sql("select * from users") is True


# ---------------------------------------------------------------------------
# tainted_paths_to
# ---------------------------------------------------------------------------


class TestTaintedPathsTo:
    def test_finds_path_from_http_param_to_sink(self):
        # endpoint -> param (http source) -> data_store (sink)
        param = GraphNode(
            id="p1",
            type=NodeType.PARAMETER,
            name="user_id",
            properties={"source": "http"},
        )
        sink = _node("ds1", NodeType.DATA_STORE)
        g = _graph(
            [param, sink],
            [_edge("p1", "ds1", EdgeType.FLOWS_TO)],
        )
        results = tainted_paths_to(g, sink_type=NodeType.DATA_STORE)
        assert len(results) >= 1
        param_node, sink_node, path = results[0]
        assert param_node.id == "p1"
        assert sink_node.id == "ds1"

    def test_no_results_when_no_http_params(self):
        param = GraphNode(
            id="p1",
            type=NodeType.PARAMETER,
            name="user_id",
            properties={"source": "config"},
        )
        sink = _node("ds1", NodeType.DATA_STORE)
        g = _graph([param, sink], [_edge("p1", "ds1", EdgeType.FLOWS_TO)])
        results = tainted_paths_to(g, sink_type=NodeType.DATA_STORE)
        assert results == []

    def test_sink_filter_respected(self):
        param = GraphNode(
            id="p1",
            type=NodeType.PARAMETER,
            name="user_id",
            properties={"source": "http"},
        )
        sink = _node("ds1", NodeType.DATA_STORE)
        g = _graph([param, sink], [_edge("p1", "ds1", EdgeType.FLOWS_TO)])
        results = tainted_paths_to(g, sink_type=NodeType.DATA_STORE, sink_filter=lambda n: False)
        assert results == []

    def test_no_results_when_no_path_exists(self):
        param = GraphNode(
            id="p1",
            type=NodeType.PARAMETER,
            name="user_id",
            properties={"source": "http"},
        )
        sink = _node("ds1", NodeType.DATA_STORE)
        g = _graph([param, sink], [])  # no edges
        results = tainted_paths_to(g, sink_type=NodeType.DATA_STORE)
        assert results == []
