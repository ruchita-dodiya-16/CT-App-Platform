"""Regex-based fallback for Python cross-file ``CALLS`` resolution.

Ports ``ct-mcp-latest/src/graph/cross_file.py`` to operate on a VirtualRepo
instead of walking disk. Only used when the AST indexer cannot confidently
resolve a call (import / call-site heuristics left unchanged).
"""

from __future__ import annotations

import re

from services.mcp_security.graph_review.indexer.py_ast_indexer import (
    _resolve_dotted_module,
)
from services.mcp_security.graph_review.indexer.virtual_repo import VirtualRepo
from services.mcp_security.graph_review.schema import (
    CodeGraph,
    EdgeType,
    GraphEdge,
    NodeType,
)

_RE_FROM_ABS = re.compile(
    r"^\s*from\s+(?P<mod>[a-zA-Z_][a-zA-Z0-9_.]*)\s+import\s+(?P<names>[^\n#]+?)\s*(?:#|$)",
)
_RE_FROM_REL = re.compile(
    r"^\s*from\s+(?P<dots>\.+)(?P<tail>[a-zA-Z0-9_.]*)\s+import\s+(?P<names>[^\n#]+?)\s*(?:#|$)",
)
_RE_IMPORT = re.compile(
    r"^\s*import\s+(?P<rest>[^\n#]+?)\s*(?:#|$)",
)
_RE_FROM_IMPORT_PAREN_ABS = re.compile(
    r"from\s+(?P<mod>[a-zA-Z_][a-zA-Z0-9_.]*)\s+import\s*\(\s*(?P<inner>[^)]+?)\s*\)",
    re.DOTALL,
)
_RE_FROM_IMPORT_PAREN_REL = re.compile(
    r"from\s+(?P<dots>\.+)(?P<tail>[a-zA-Z0-9_.]*)\s+import\s*\(\s*(?P<inner>[^)]+?)\s*\)",
    re.DOTALL,
)


def parse_def_block_starting_at(
    lines: list[str],
    start_0: int,
) -> tuple[str, str, int] | None:
    """Parse a ``def`` whose parameter list may span multiple lines."""
    buf: list[str] = []
    for j in range(start_0, min(start_0 + 48, len(lines))):
        buf.append(lines[j])
        merged = "\n".join(buf)
        match = re.match(
            r"^\s*def\s+(?P<name>[A-Za-z_]\w*)\s*\((?P<args>.*?)\)\s*(?:->[^\n:]+)?\s*:\s*",
            merged,
            re.DOTALL,
        )
        if match:
            args_flat = re.sub(r"\s+", " ", (match.group("args") or "").strip())
            return match.group("name"), args_flat, j
    return None


def _flatten_paren_from_imports(text: str) -> str:
    text = _RE_FROM_IMPORT_PAREN_REL.sub(
        lambda m: (
            f"from {m.group('dots')}{m.group('tail') or ''} import " + re.sub(r"\s+", " ", m.group("inner").strip())
        ),
        text,
    )
    text = _RE_FROM_IMPORT_PAREN_ABS.sub(
        lambda m: f"from {m.group('mod')} import " + re.sub(r"\s+", " ", m.group("inner").strip()),
        text,
    )
    return text


def _split_top_level_commas(value: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    cur: list[str] = []
    for ch in value:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append("".join(cur).strip())
    return [p for p in parts if p]


def _split_import_names(blob: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for part in _split_top_level_commas(blob):
        part = part.strip()
        if not part or part == "*":
            continue
        if " as " in part:
            a, b = part.split(" as ", 1)
            out.append((a.strip(), b.strip()))
        else:
            out.append((part, part))
    return out


def _rel_package_base_parts(
    current_rel: str,
    strip_levels: int,
) -> list[str] | None:
    parts = current_rel.split("/")[:-1]
    for _ in range(strip_levels):
        if not parts:
            return None
        parts = parts[:-1]
    return parts


def _parse_import_bindings(
    *,
    text: str,
    repo: VirtualRepo,
    current_rel: str,
) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    symbol_map: dict[str, tuple[str, str]] = {}
    module_prefix_map: dict[str, str] = {}
    text = _flatten_paren_from_imports(text)
    lines = text.splitlines()

    for line in lines:
        m_rel = _RE_FROM_REL.match(line)
        if m_rel:
            dots = m_rel.group("dots") or ""
            tail = (m_rel.group("tail") or "").strip().rstrip(".")
            names_blob = m_rel.group("names") or ""
            strip = len(dots) - 1
            base = _rel_package_base_parts(current_rel, strip)
            if base is None:
                continue
            if tail:
                dotted = ".".join(base + tail.split("."))
                file_rel = _resolve_dotted_module(repo, dotted)
                if not file_rel:
                    continue
                for exported, local in _split_import_names(names_blob):
                    symbol_map[local] = (file_rel, exported.split(".")[-1])
            else:
                for exported, local in _split_import_names(names_blob):
                    dotted = ".".join(base + [exported.split(".")[0]])
                    file_rel = _resolve_dotted_module(repo, dotted)
                    if file_rel:
                        symbol_map[local] = (
                            file_rel,
                            exported.split(".")[-1],
                        )
            continue

        m_abs = _RE_FROM_ABS.match(line)
        if m_abs and not m_abs.group("mod").startswith("."):
            mod = m_abs.group("mod")
            file_rel = _resolve_dotted_module(repo, mod)
            if not file_rel:
                continue
            for exported, local in _split_import_names(m_abs.group("names")):
                symbol_map[local] = (file_rel, exported.split(".")[-1])
            continue

        m_imp = _RE_IMPORT.match(line)
        if m_imp:
            for part in _split_top_level_commas(m_imp.group("rest")):
                part = part.strip()
                if not part:
                    continue
                if " as " in part:
                    mod, alias = part.split(" as ", 1)
                    mod, alias = mod.strip(), alias.strip()
                else:
                    mod = part.strip()
                    alias = mod
                file_rel = _resolve_dotted_module(repo, mod)
                if file_rel:
                    module_prefix_map[alias] = file_rel
                    module_prefix_map[mod] = file_rel

    return symbol_map, module_prefix_map


def _func_line_ranges(lines: list[str]) -> list[tuple[str, int, int]]:
    func_starts: list[tuple[str, int]] = []
    i = 0
    while i < len(lines):
        if not re.match(r"^\s*def\s+[A-Za-z_]\w*\s*\(", lines[i]):
            i += 1
            continue
        parsed = parse_def_block_starting_at(lines, i)
        if not parsed:
            i += 1
            continue
        name, _, end_sig_0 = parsed
        func_starts.append((name, i + 1))
        i = end_sig_0 + 1
    ranges: list[tuple[str, int, int]] = []
    for j, (name, start) in enumerate(func_starts):
        end = func_starts[j + 1][1] - 1 if j + 1 < len(func_starts) else len(lines)
        ranges.append((name, start, end))
    return ranges


def _build_fn_lookup(
    blobs: list[CodeGraph],
) -> dict[tuple[str, str], list[str]]:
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


def _edge_key(edge: GraphEdge) -> tuple[str, str, str]:
    return (edge.source, edge.target, edge.type.value)


def add_cross_file_call_edges(
    *,
    blobs: list[CodeGraph],
    repo: VirtualRepo,
) -> None:
    """Mutate each blob's ``edges`` list with regex-derived CALLS edges."""
    fn_lookup = _build_fn_lookup(blobs)

    for graph in blobs:
        if not graph.file or not graph.file.path:
            continue
        rel = graph.file.path.replace("\\", "/")
        if not repo.exists(rel):
            continue
        text = repo.read(rel)
        lines = text.splitlines()
        symbol_map, module_prefix_map = _parse_import_bindings(
            text=text,
            repo=repo,
            current_rel=rel,
        )

        existing = {_edge_key(edge) for edge in graph.edges}

        def add_edge(src: str, tgt: str) -> None:
            key = (src, tgt, EdgeType.CALLS.value)
            if key in existing:
                return
            existing.add(key)
            graph.edges.append(
                GraphEdge(
                    source=src,
                    target=tgt,
                    type=EdgeType.CALLS,
                    source_analysis="indexer:py:cross_file",
                )
            )

        prefix = "py:" + re.sub(r"[^A-Za-z0-9_]+", "_", rel).strip("_")

        for fn_name, start_ln, end_ln in _func_line_ranges(lines):
            body = "\n".join(lines[start_ln - 1 : end_ln])
            caller_id = f"{prefix}:fn:{fn_name}"
            if not any(node.id == caller_id for node in graph.nodes):
                continue

            for local, (tfile, exported) in symbol_map.items():
                if tfile == rel:
                    continue
                if not re.search(
                    rf"(?:^|[^A-Za-z0-9_]){re.escape(local)}\s*\(",
                    body,
                    re.MULTILINE,
                ):
                    continue
                targets = fn_lookup.get((tfile, exported), [])
                if len(targets) != 1:
                    continue
                add_edge(caller_id, targets[0])

            for alias, tfile in module_prefix_map.items():
                if tfile == rel:
                    continue
                pat = rf"(?:^|[^A-Za-z0-9_]){re.escape(alias)}\.([A-Za-z_]\w*)\s*\("
                for match in re.finditer(pat, body, re.MULTILINE):
                    callee = match.group(1)
                    targets = fn_lookup.get((tfile, callee), [])
                    if len(targets) != 1:
                        continue
                    add_edge(caller_id, targets[0])
