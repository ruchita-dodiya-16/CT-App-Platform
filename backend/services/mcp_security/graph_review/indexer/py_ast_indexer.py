"""Python AST indexer driven by a :class:`VirtualRepo`.

Structural port of ``ct-mcp-latest/src/graph/py_ast_indexer.py`` with all
filesystem access replaced by :class:`VirtualRepo` lookups so the indexer can
run inside the FastAPI backend without disk access.

Covered constructs (pre-order, parents before children):

- Module root + ``IMPORTS`` edges to other known modules
- ``FunctionDef`` / ``AsyncFunctionDef`` at module, class and nested scope
- FastAPI route decorators + ``ENDPOINT`` + ``PARAMETER`` nodes
- Local body edges (SQL / HTTP / logging / sanitizer / auth) via
  :func:`body_edges.emit_python_body_edges`
- Cross-file call sites deferred to ``project_link.finalize_python_ast_calls``
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from services.mcp_security.graph_review.indexer.body_edges import emit_python_body_edges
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


def _resolve_dotted_module(repo: VirtualRepo, dotted: str) -> str | None:
    dotted = dotted.strip().lstrip(".")
    if not dotted:
        return None
    rel_py = dotted.replace(".", "/") + ".py"
    rel_init = dotted.replace(".", "/") + "/__init__.py"
    for cand in (rel_py, rel_init):
        if repo.exists(cand):
            return cand
    return None


def _relative_package_parts(current_rel: str, level: int) -> list[str] | None:
    parts = current_rel.split("/")[:-1]
    for _ in range(level):
        if not parts:
            return None
        parts = parts[:-1]
    return parts


def _resolve_relative_from(
    *,
    repo: VirtualRepo,
    current_rel: str,
    level: int,
    tail: str | None,
    known: set[str],
) -> str | None:
    base = _relative_package_parts(current_rel, level)
    if base is None:
        return None
    if tail:
        dotted = ".".join(base + tail.split("."))
        cand = _resolve_dotted_module(repo, dotted)
        if cand and cand in known:
            return cand
    return None


def _resolve_import_source(
    *,
    repo: VirtualRepo,
    current_rel: str,
    node: ast.ImportFrom,
    known: set[str],
) -> str | None:
    if node.level == 0 and node.module:
        cand = _resolve_dotted_module(repo, node.module)
        if cand and cand in known:
            return cand
        return None
    if node.level > 0:
        tail = node.module or ""
        return _resolve_relative_from(
            repo=repo,
            current_rel=current_rel,
            level=node.level - 1,
            tail=tail or None,
            known=known,
        )
    return None


@dataclass
class PyAstPending:
    """Cross-file call sites for the project-link finalisation step."""

    file_rel: str
    calls: list[tuple[str, str, str]] = field(default_factory=list)


def _http_method_from_attr(name: str) -> str | None:
    lowered = name.lower()
    if lowered in ("get", "post", "put", "patch", "delete"):
        return lowered.upper()
    return None


def _extract_route_path(decorator_call: ast.Call) -> str | None:
    if not decorator_call.args:
        return None
    first = decorator_call.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


def _iter_all_functions(
    module: ast.Module,
) -> list[tuple[str, ast.AST, str | None]]:
    """Pre-order iteration of every (qualname, fdef, enclosing_fn_qualname)."""
    collected: list[tuple[str, ast.AST, str | None]] = []

    def walk(node: ast.AST, prefix: str, enclosing: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qname = f"{prefix}{child.name}"
                collected.append((qname, child, enclosing))
                walk(child, f"{qname}.", qname)
            elif isinstance(child, ast.ClassDef):
                walk(child, f"{prefix}{child.name}.", enclosing)
            else:
                walk(child, prefix, enclosing)

    walk(module, "", None)
    return collected


def _local_body_text(text: str, fdef: ast.AST) -> str:
    """Source of ``fdef`` excluding nested function / class bodies."""
    parts: list[str] = []
    for statement in getattr(fdef, "body", []):
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        segment = ast.get_source_segment(text, statement)
        if segment:
            parts.append(segment)
    return "\n".join(parts)


def _iter_local_calls(fdef: ast.AST):
    stack: list[ast.AST] = [fdef]
    while stack:
        cur = stack.pop()
        for child in ast.iter_child_nodes(cur):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(child, ast.Call):
                yield child
            stack.append(child)


def index_python_file_ast(
    *,
    repo: VirtualRepo,
    rel: str,
    repo_id: str,
    known: set[str],
) -> tuple[CodeGraph, PyAstPending]:
    text = repo.read(rel)
    prefix = "py:" + _id_safe(rel)
    mod_id = f"{prefix}:mod:_file"

    nodes: list[GraphNode] = []
    edges: list[GraphEdge] = []
    pending = PyAstPending(file_rel=rel)

    nodes.append(
        GraphNode(
            id=mod_id,
            type=NodeType.MODULE,
            name=rel,
            qualified_name=f"{rel}::<module>",
            trust_zone=TrustZone.INTERNAL,
            file_path=rel,
            language="python",
            start_line=1,
            properties={"kind": "python_module"},
        )
    )

    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError:
        return (
            CodeGraph(
                repo_id=repo_id,
                file=FileBlob(path=rel, language="python", parse_status="syntax_error"),
                nodes=nodes,
                edges=edges,
            ),
            pending,
        )

    import_map: dict[str, tuple[str, str]] = {}

    def _register_import_from(node: ast.ImportFrom) -> None:
        source = _resolve_import_source(
            repo=repo,
            current_rel=rel,
            node=node,
            known=known,
        )
        if not source:
            return
        tgt_mod = f"py:{_id_safe(source)}:mod:_file"
        if not any(existing.id == tgt_mod for existing in nodes):
            nodes.append(
                GraphNode(
                    id=tgt_mod,
                    type=NodeType.MODULE,
                    name=source,
                    qualified_name=f"{source}::<module>",
                    trust_zone=TrustZone.INTERNAL,
                    file_path=source,
                    language="python",
                    properties={"kind": "python_module", "stub": "true"},
                )
            )
        edges.append(
            GraphEdge(
                source=mod_id,
                target=tgt_mod,
                type=EdgeType.IMPORTS,
                source_analysis="indexer:py:ast",
                properties={"line": str(node.lineno or 0)},
            )
        )
        for alias in node.names:
            if alias.name == "*":
                continue
            local = alias.asname or alias.name
            import_map[local] = (source, alias.name)

    def _register_import(node: ast.Import) -> None:
        for alias in node.names:
            dotted = alias.name
            cand = _resolve_dotted_module(repo, dotted)
            if not cand or cand not in known:
                continue
            tgt_mod = f"py:{_id_safe(cand)}:mod:_file"
            if not any(existing.id == tgt_mod for existing in nodes):
                nodes.append(
                    GraphNode(
                        id=tgt_mod,
                        type=NodeType.MODULE,
                        name=cand,
                        qualified_name=f"{cand}::<module>",
                        trust_zone=TrustZone.INTERNAL,
                        file_path=cand,
                        language="python",
                        properties={"kind": "python_module", "stub": "true"},
                    )
                )
            edges.append(
                GraphEdge(
                    source=mod_id,
                    target=tgt_mod,
                    type=EdgeType.IMPORTS,
                    source_analysis="indexer:py:ast",
                )
            )
            local = alias.asname or alias.name.split(".")[-1]
            import_map[local] = (cand, alias.name.split(".")[-1])

    def _collect_import_nodes(body):
        for node in body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                yield node
            elif isinstance(node, ast.ClassDef):
                for member in node.body:
                    if isinstance(member, (ast.Import, ast.ImportFrom)):
                        yield member

    for node in _collect_import_nodes(tree.body):
        if isinstance(node, ast.ImportFrom):
            _register_import_from(node)
        else:
            _register_import(node)

    router_names: set[str] = {"app", "router"}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Attribute)
                    and node.value.func.attr == "APIRouter"
                ):
                    router_names.add(target.id)

    fn_id_by_qual: dict[str, str] = {}
    for qname, fdef, parent_fn_qual in _iter_all_functions(tree):
        simple = fdef.name
        fn_id = f"{prefix}:fn:{_id_safe(qname)}"
        fn_id_by_qual[qname] = fn_id
        lineno = getattr(fdef, "lineno", None) or 1
        end_lineno = getattr(fdef, "end_lineno", None) or lineno

        is_sanitizer = bool(
            re.match(r"_?(assert_safe_|validate_|sanitize_|verify_|is_safe_)", simple),
        )
        is_auth = bool(
            re.match(
                r"(require_|check_|assert_|verify_)(auth|permission|owner|access)",
                simple,
            ),
        )
        fn_type = NodeType.FUNCTION
        if is_sanitizer:
            fn_type = NodeType.SANITIZER
        elif is_auth:
            fn_type = NodeType.AUTH_CHECK

        scope = "nested" if parent_fn_qual else ("method" if "." in qname else "module")
        nodes.append(
            GraphNode(
                id=fn_id,
                type=fn_type,
                name=simple,
                qualified_name=f"{rel}::{qname}",
                trust_zone=TrustZone.INTERNAL,
                file_path=rel,
                start_line=lineno,
                end_line=end_lineno,
                language="python",
                properties={"scope": scope, "qualname": qname},
            )
        )
        parent_id = fn_id_by_qual[parent_fn_qual] if parent_fn_qual else mod_id
        edges.append(
            GraphEdge(
                source=parent_id,
                target=fn_id,
                type=EdgeType.DEFINES,
                source_analysis="indexer:py:ast",
            )
        )

        pending_routes: list[tuple[str, str]] = []
        for decorator in fdef.decorator_list:
            if not isinstance(decorator, ast.Call):
                continue
            func = decorator.func
            if not isinstance(func, ast.Attribute):
                continue
            if not isinstance(func.value, ast.Name):
                continue
            if func.value.id not in router_names:
                continue
            method = _http_method_from_attr(func.attr)
            if not method:
                continue
            route = _extract_route_path(decorator)
            if route:
                pending_routes.append((method, route))

        for method, route in pending_routes:
            ep_id = f"{prefix}:ep:{_id_safe(method + route)}"
            nodes.append(
                GraphNode(
                    id=ep_id,
                    type=NodeType.ENDPOINT,
                    name=f"{method} {route}",
                    qualified_name=f"{rel}::{method} {route}",
                    trust_zone=TrustZone.EXTERNAL,
                    file_path=rel,
                    start_line=lineno,
                    language="python",
                    properties={
                        "framework": "fastapi",
                        "http_method": method,
                        "route": route,
                    },
                )
            )
            edges.append(
                GraphEdge(
                    source=ep_id,
                    target=fn_id,
                    type=EdgeType.CALLS,
                    source_analysis="indexer:py:ast",
                )
            )

        if pending_routes:
            for arg in fdef.args.args + fdef.args.kwonlyargs:
                pname = arg.arg
                if pname in ("self", "cls", "request"):
                    continue
                pid = f"{prefix}:p:{_id_safe(qname)}:{pname}"
                nodes.append(
                    GraphNode(
                        id=pid,
                        type=NodeType.PARAMETER,
                        name=pname,
                        qualified_name=f"{rel}::{simple}({pname})",
                        trust_zone=TrustZone.EXTERNAL,
                        file_path=rel,
                        start_line=lineno,
                        language="python",
                        properties={"source": "http"},
                    )
                )
                for method, route in pending_routes:
                    ep_id = f"{prefix}:ep:{_id_safe(method + route)}"
                    edges.append(
                        GraphEdge(
                            source=ep_id,
                            target=pid,
                            type=EdgeType.RECEIVES_INPUT,
                            source_analysis="indexer:py:ast",
                        )
                    )
                edges.append(
                    GraphEdge(
                        source=pid,
                        target=fn_id,
                        type=EdgeType.FLOWS_TO,
                        source_analysis="indexer:py:ast",
                    )
                )

        body_text = _local_body_text(text, fdef)
        db_store_id = f"{prefix}:db:_connection"
        db_added_ref = [
            any(existing.id == db_store_id for existing in nodes),
        ]
        emit_python_body_edges(
            fn_id=fn_id,
            body=body_text,
            prefix=prefix,
            rel=rel,
            nodes=nodes,
            edges=edges,
            db_store_id=db_store_id,
            db_added_ref=db_added_ref,
        )

        for call in _iter_local_calls(fdef):
            callee_name: str | None = None
            if isinstance(call.func, ast.Name):
                callee_name = call.func.id
            elif isinstance(call.func, ast.Attribute) and isinstance(
                call.func.value,
                ast.Name,
            ):
                base = call.func.value.id
                attr = call.func.attr
                if base in import_map:
                    trel, _ = import_map[base]
                    if trel != rel:
                        pending.calls.append((fn_id, trel, attr))
                callee_name = None
            if callee_name and callee_name in import_map:
                trel, sym = import_map[callee_name]
                if trel != rel:
                    pending.calls.append((fn_id, trel, sym))

    return (
        CodeGraph(
            repo_id=repo_id,
            file=FileBlob(path=rel, language="python"),
            nodes=nodes,
            edges=edges,
        ),
        pending,
    )
