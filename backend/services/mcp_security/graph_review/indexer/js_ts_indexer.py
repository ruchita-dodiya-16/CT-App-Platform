"""JS / TS Tree-sitter indexer driven by a :class:`VirtualRepo`.

Emits modules, imports, endpoints, functions, parameters, external calls and
template-SQL data stores compatible with the Python detection rules.
Ports ``ct-mcp-latest/src/graph/js_ts_indexer.py`` with all filesystem access
replaced by VirtualRepo reads.
"""

from __future__ import annotations

import re

from tree_sitter import Parser
from tree_sitter_language_pack import get_language

from services.mcp_security.graph_review.indexer.virtual_repo import VirtualRepo
from services.mcp_security.graph_review.schema import (
    CodeGraph,
    EdgeType,
    FileBlob,
    GraphEdge,
    GraphNode,
    NodeType,
    TrustZone,
)


def _id_safe(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", value).strip("_")


_JS_EXT_CANDIDATES: tuple[str, ...] = (
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".cjs",
)
_JS_INDEX_CANDIDATES: tuple[str, ...] = (
    "/index.ts",
    "/index.js",
    "/index.tsx",
    "/index.mjs",
)


def _normalize_posix(parts: list[str]) -> str:
    out: list[str] = []
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            if out:
                out.pop()
            continue
        out.append(part)
    return "/".join(out)


def _resolve_js_import_path(
    *,
    current_rel: str,
    spec: str,
    known: set[str],
) -> str | None:
    """Resolve ``./rel`` / ``../rel`` imports against a VirtualRepo keyset."""
    spec = spec.strip().strip('"').strip("'")
    if not spec.startswith("."):
        return None
    base_parts = current_rel.split("/")[:-1]
    spec_parts = spec.split("/")
    rel = _normalize_posix(base_parts + spec_parts)
    if rel in known:
        return rel
    for ext in _JS_EXT_CANDIDATES:
        cand = rel + ext
        if cand in known:
            return cand
    for idx in _JS_INDEX_CANDIDATES:
        cand = rel + idx
        if cand in known:
            return cand
    return None


def _collect_strings(node, text: bytes) -> list[str]:
    out: list[str] = []
    if node.type == "string":
        raw = text[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
        out.append(raw.strip("'\""))
    for child in node.children:
        out.extend(_collect_strings(child, text))
    return out


def _find_child(node, typ: str):
    for child in node.children:
        if child.type == typ:
            return child
    return None


def _emit_js_handler_sinks(
    *,
    fn_id: str,
    scope_node,
    text_b: bytes,
    prefix: str,
    rel: str,
    language: str,
    nodes: list[GraphNode],
    edges: list[GraphEdge],
) -> None:
    body_text = text_b[scope_node.start_byte : scope_node.end_byte].decode(
        "utf-8",
        errors="replace",
    )
    if re.search(r"\bfetch\s*\(", body_text):
        ext_id = f"{prefix}:ext:fetch"
        if not any(n.id == ext_id for n in nodes):
            nodes.append(
                GraphNode(
                    id=ext_id,
                    type=NodeType.EXTERNAL_CALL,
                    name="fetch",
                    qualified_name=f"{rel}::fetch",
                    trust_zone=TrustZone.EXTERNAL,
                    file_path=rel,
                    language=language,
                    properties={"library": "fetch"},
                )
            )
        if not any(e.source == fn_id and e.target == ext_id for e in edges):
            edges.append(
                GraphEdge(
                    source=fn_id,
                    target=ext_id,
                    type=EdgeType.EXTERNAL_REQUEST,
                    source_analysis=f"indexer:{language}:ts",
                )
            )
    if (
        "`" in body_text
        and "${" in body_text
        and re.search(r"(SELECT|INSERT|UPDATE|DELETE|FROM|WHERE)", body_text, re.I)
    ):
        db_id = f"{prefix}:db:_connection"
        if not any(n.id == db_id for n in nodes):
            nodes.append(
                GraphNode(
                    id=db_id,
                    type=NodeType.DATA_STORE,
                    name="js:template_sql",
                    qualified_name=f"{rel}::template_sql",
                    trust_zone=TrustZone.DATA_LAYER,
                    file_path=rel,
                    language=language,
                    properties={
                        "query_type": "fstring_sql",
                        "is_parameterized": "false",
                    },
                )
            )
        if not any(e.source == fn_id and e.target == db_id for e in edges):
            edges.append(
                GraphEdge(
                    source=fn_id,
                    target=db_id,
                    type=EdgeType.QUERIES,
                    source_analysis=f"indexer:{language}:ts",
                    properties={"has_fstring": "true"},
                )
            )


def _index_js_like(
    *,
    repo: VirtualRepo,
    rel: str,
    repo_id: str,
    known_relpaths: set[str],
    language: str,
) -> CodeGraph:
    text = repo.read(rel)
    text_b = text.encode("utf-8", errors="replace")
    lang_tag = "javascript" if language == "javascript" else "typescript"
    parser = Parser(get_language(lang_tag))
    tree = parser.parse(text_b)
    prefix = ("js" if language == "javascript" else "ts") + ":" + _id_safe(rel)
    mod_id = f"{prefix}:mod:_file"

    nodes: list[GraphNode] = []
    edges: list[GraphEdge] = []

    def add_node(node: GraphNode) -> None:
        nodes.append(node)

    def add_edge(edge: GraphEdge) -> None:
        edges.append(edge)

    add_node(
        GraphNode(
            id=mod_id,
            type=NodeType.MODULE,
            name=rel,
            qualified_name=f"{rel}::<module>",
            trust_zone=TrustZone.INTERNAL,
            file_path=rel,
            language=language,
            properties={"kind": f"{language}_module"},
        )
    )

    def walk_imports(node) -> None:
        if node.type == "import_statement":
            specs = _collect_strings(node, text_b)
            for spec in specs:
                target = _resolve_js_import_path(
                    current_rel=rel,
                    spec=spec,
                    known=known_relpaths,
                )
                if not target:
                    continue
                pfx_lang = "js" if target.endswith((".js", ".mjs", ".cjs")) else "ts"
                tgt_mod = f"{pfx_lang}:{_id_safe(target)}:mod:_file"
                if not any(n.id == tgt_mod for n in nodes):
                    add_node(
                        GraphNode(
                            id=tgt_mod,
                            type=NodeType.MODULE,
                            name=target,
                            qualified_name=f"{target}::<module>",
                            trust_zone=TrustZone.INTERNAL,
                            file_path=target,
                            language=language,
                            properties={"kind": "stub_module"},
                        )
                    )
                add_edge(
                    GraphEdge(
                        source=mod_id,
                        target=tgt_mod,
                        type=EdgeType.IMPORTS,
                        source_analysis=f"indexer:{language}:ts",
                    )
                )
        for child in node.children:
            walk_imports(child)

    walk_imports(tree.root_node)

    def walk_routes(node, depth: int = 0) -> None:
        if node.type == "call_expression":
            fn_n = node.child_by_field_name("function")
            if fn_n is None and node.children:
                fn_n = node.children[0]
            if fn_n and fn_n.type == "member_expression":
                prop = fn_n.child_by_field_name("property")
                verb = None
                if prop and prop.type == "property_identifier":
                    verb = (text_b[prop.start_byte : prop.end_byte].decode("utf-8") or "").lower()
                if verb in {"get", "post", "put", "patch", "delete"}:
                    args = [c for c in node.children if c.type == "arguments"]
                    if args:
                        arg0 = _find_child(args[0], "string")
                        if arg0:
                            route = text_b[arg0.start_byte : arg0.end_byte].decode("utf-8").strip("'\"")
                            meth = verb.upper()
                            handler = None
                            for c in args[0].children:
                                if c.type in ("arrow_function", "function_expression"):
                                    handler = c
                                    break
                            if handler is None:
                                for c in args[0].children:
                                    if c.type == "parenthesized_expression":
                                        for cc in c.children:
                                            if cc.type in (
                                                "arrow_function",
                                                "function_expression",
                                            ):
                                                handler = cc
                                                break
                            if handler:
                                line = node.start_point[0] + 1
                                fn_name = f"route_{meth}_{_id_safe(route)}_{line}"
                                fn_id = f"{prefix}:fn:{fn_name}"
                                add_node(
                                    GraphNode(
                                        id=fn_id,
                                        type=NodeType.FUNCTION,
                                        name=fn_name,
                                        qualified_name=f"{rel}::{fn_name}",
                                        trust_zone=TrustZone.INTERNAL,
                                        file_path=rel,
                                        start_line=line,
                                        end_line=handler.end_point[0] + 1,
                                        language=language,
                                        properties={"scope": "route"},
                                    )
                                )
                                add_edge(
                                    GraphEdge(
                                        source=mod_id,
                                        target=fn_id,
                                        type=EdgeType.DEFINES,
                                        source_analysis=f"indexer:{language}:ts",
                                    )
                                )
                                ep_id = f"{prefix}:ep:{_id_safe(meth + route)}"
                                add_node(
                                    GraphNode(
                                        id=ep_id,
                                        type=NodeType.ENDPOINT,
                                        name=f"{meth} {route}",
                                        qualified_name=f"{rel}::{meth} {route}",
                                        trust_zone=TrustZone.EXTERNAL,
                                        file_path=rel,
                                        start_line=line,
                                        language=language,
                                        properties={
                                            "framework": "express",
                                            "http_method": meth,
                                            "route": route,
                                        },
                                    )
                                )
                                add_edge(
                                    GraphEdge(
                                        source=ep_id,
                                        target=fn_id,
                                        type=EdgeType.CALLS,
                                        source_analysis=f"indexer:{language}:ts",
                                    )
                                )
                                params = _find_child(handler, "formal_parameters")
                                if params:
                                    for param in params.children:
                                        if param.type in (
                                            "identifier",
                                            "required_parameter",
                                            "optional_parameter",
                                        ):
                                            pid_node = param
                                            if param.type != "identifier":
                                                pid_node = _find_child(
                                                    param,
                                                    "identifier",
                                                )
                                            if pid_node is None:
                                                continue
                                            pname = text_b[pid_node.start_byte : pid_node.end_byte].decode("utf-8")
                                            if pname in ("req", "res", "next"):
                                                pid = f"{prefix}:p:{fn_name}:{pname}"
                                                add_node(
                                                    GraphNode(
                                                        id=pid,
                                                        type=NodeType.PARAMETER,
                                                        name=pname,
                                                        qualified_name=f"{rel}::{fn_name}({pname})",
                                                        trust_zone=TrustZone.EXTERNAL,
                                                        file_path=rel,
                                                        start_line=line,
                                                        language=language,
                                                        properties={"source": "http"},
                                                    )
                                                )
                                                add_edge(
                                                    GraphEdge(
                                                        source=ep_id,
                                                        target=pid,
                                                        type=EdgeType.RECEIVES_INPUT,
                                                        source_analysis=f"indexer:{language}:ts",
                                                    )
                                                )
                                                add_edge(
                                                    GraphEdge(
                                                        source=pid,
                                                        target=fn_id,
                                                        type=EdgeType.FLOWS_TO,
                                                        source_analysis=f"indexer:{language}:ts",
                                                    )
                                                )
                                _emit_js_handler_sinks(
                                    fn_id=fn_id,
                                    scope_node=handler,
                                    text_b=text_b,
                                    prefix=prefix,
                                    rel=rel,
                                    language=language,
                                    nodes=nodes,
                                    edges=edges,
                                )
        for child in node.children:
            walk_routes(child, depth + 1)

    walk_routes(tree.root_node)

    def _text(node) -> str:
        return text_b[node.start_byte : node.end_byte].decode(
            "utf-8",
            errors="replace",
        )

    def _emit_fn_node(name: str, tree_node, line: int, scope: str) -> None:
        fn_id = f"{prefix}:fn:{_id_safe(name)}_{line}"
        if any(n.id == fn_id for n in nodes):
            return
        end_line = tree_node.end_point[0] + 1
        add_node(
            GraphNode(
                id=fn_id,
                type=NodeType.FUNCTION,
                name=name,
                qualified_name=f"{rel}::{name}",
                trust_zone=TrustZone.INTERNAL,
                file_path=rel,
                start_line=line,
                end_line=end_line,
                language=language,
                properties={"scope": scope},
            )
        )
        add_edge(
            GraphEdge(
                source=mod_id,
                target=fn_id,
                type=EdgeType.DEFINES,
                source_analysis=f"indexer:{language}:ts",
            )
        )
        _emit_js_handler_sinks(
            fn_id=fn_id,
            scope_node=tree_node,
            text_b=text_b,
            prefix=prefix,
            rel=rel,
            language=language,
            nodes=nodes,
            edges=edges,
        )

    def walk_generic(node) -> None:
        ntype = node.type
        if ntype == "function_declaration":
            nm_n = node.child_by_field_name("name")
            if nm_n is not None:
                _emit_fn_node(_text(nm_n), node, node.start_point[0] + 1, "module")
        elif ntype == "method_definition":
            nm_n = node.child_by_field_name("name")
            if nm_n is not None:
                _emit_fn_node(_text(nm_n), node, node.start_point[0] + 1, "method")
        elif ntype == "variable_declarator":
            nm_n = node.child_by_field_name("name")
            val_n = node.child_by_field_name("value")
            if nm_n is not None and val_n is not None and val_n.type in ("arrow_function", "function_expression"):
                _emit_fn_node(
                    _text(nm_n),
                    val_n,
                    val_n.start_point[0] + 1,
                    "module",
                )
        elif ntype == "pair":
            key_n = node.child_by_field_name("key")
            val_n = node.child_by_field_name("value")
            if key_n is not None and val_n is not None and val_n.type in ("arrow_function", "function_expression"):
                _emit_fn_node(
                    _text(key_n).strip("\"'"),
                    val_n,
                    val_n.start_point[0] + 1,
                    "property",
                )
        for child in node.children:
            walk_generic(child)

    walk_generic(tree.root_node)

    return CodeGraph(
        repo_id=repo_id,
        file=FileBlob(path=rel, language=language),
        nodes=nodes,
        edges=edges,
    )


def index_javascript_file(
    *,
    repo: VirtualRepo,
    rel: str,
    repo_id: str,
    known_relpaths: set[str],
) -> CodeGraph:
    return _index_js_like(
        repo=repo,
        rel=rel,
        repo_id=repo_id,
        known_relpaths=known_relpaths,
        language="javascript",
    )


def index_typescript_file(
    *,
    repo: VirtualRepo,
    rel: str,
    repo_id: str,
    known_relpaths: set[str],
) -> CodeGraph:
    return _index_js_like(
        repo=repo,
        rel=rel,
        repo_id=repo_id,
        known_relpaths=known_relpaths,
        language="typescript",
    )
