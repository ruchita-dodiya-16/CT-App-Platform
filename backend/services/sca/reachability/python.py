"""Python static reachability via the standard ``ast`` module.

Tracks aliases introduced by ``import``, ``import as``, and ``from import``;
records evidence for imports plus shallow call/attribute usage.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from services.sca.models import StaticReachabilityEvidence
from services.sca.reachability.patterns import excerpt

_REGEX_IMPORT = re.compile(r"^\s*import\s+([\w\.]+)(?:\s+as\s+(\w+))?")
_REGEX_FROM = re.compile(r"^\s*from\s+([\w\.]+)\s+import\s+(.+)")


@dataclass
class _BindingMap:
    package_to_keys: dict[str, set[str]]
    aliases: dict[str, set[str]]
    imported_symbols: dict[str, set[str]]


def _split_root(module: str) -> str:
    return (module or "").split(".", 1)[0].lower()


def collect_evidence(
    *,
    path: str,
    content: str,
    candidate_to_keys: dict[str, set[str]],
    parser_warnings: list[str],
) -> dict[str, list[StaticReachabilityEvidence]]:
    out: dict[str, list[StaticReachabilityEvidence]] = {}
    if not content:
        return out
    lines = content.splitlines()
    bindings = _BindingMap(package_to_keys={}, aliases={}, imported_symbols={})
    try:
        tree = ast.parse(content, filename=path)
        used_ast = True
    except (SyntaxError, ValueError):
        parser_warnings.append(f"reachability_parse_failed:{path}")
        tree = None
        used_ast = False

    if used_ast and tree is not None:
        _walk_ast(
            tree=tree,
            path=path,
            lines=lines,
            candidate_to_keys=candidate_to_keys,
            bindings=bindings,
            out=out,
        )
    else:
        _regex_fallback(
            path=path,
            lines=lines,
            candidate_to_keys=candidate_to_keys,
            bindings=bindings,
            out=out,
        )

    return out


def _record(
    out: dict[str, list[StaticReachabilityEvidence]],
    keys: set[str],
    *,
    kind: str,
    path: str,
    line: int,
    symbol: str | None,
    line_text: str,
) -> None:
    evidence = StaticReachabilityEvidence(
        kind=kind,  # type: ignore[arg-type]
        file=path,
        line=line,
        symbol=symbol,
        excerpt=excerpt(line_text),
    )
    for key in keys:
        bucket = out.setdefault(key, [])
        bucket.append(evidence)


def _walk_ast(
    *,
    tree: ast.AST,
    path: str,
    lines: list[str],
    candidate_to_keys: dict[str, set[str]],
    bindings: _BindingMap,
    out: dict[str, list[StaticReachabilityEvidence]],
) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = _split_root(alias.name)
                keys = candidate_to_keys.get(root) or set()
                if not keys:
                    continue
                binding = alias.asname or alias.name.split(".", 1)[0]
                bindings.aliases.setdefault(binding, set()).update(keys)
                bindings.package_to_keys.setdefault(root, set()).update(keys)
                line_text = lines[node.lineno - 1] if 0 <= node.lineno - 1 < len(lines) else ""
                _record(out, keys, kind="import", path=path, line=node.lineno, symbol=binding, line_text=line_text)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            root = _split_root(module)
            keys = candidate_to_keys.get(root) or set()
            if not keys:
                continue
            line_text = lines[node.lineno - 1] if 0 <= node.lineno - 1 < len(lines) else ""
            for alias in node.names:
                if alias.name == "*":
                    continue
                binding = alias.asname or alias.name
                bindings.aliases.setdefault(binding, set()).update(keys)
                bindings.imported_symbols.setdefault(binding, set()).update(keys)
                _record(out, keys, kind="from_import", path=path, line=node.lineno, symbol=binding, line_text=line_text)

    if not bindings.aliases:
        return

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            keys, _symbol = _resolve_assigned_value(node.value, bindings)
            if not keys:
                continue
            for target in node.targets:
                for binding in _assignment_targets(target):
                    bindings.aliases.setdefault(binding, set()).update(keys)
        elif isinstance(node, ast.AnnAssign):
            keys, _symbol = _resolve_assigned_value(node.value, bindings)
            if not keys:
                continue
            for binding in _assignment_targets(node.target):
                bindings.aliases.setdefault(binding, set()).update(keys)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            keys, symbol = _resolve_call(node, bindings)
            if not keys:
                continue
            line_text = lines[node.lineno - 1] if 0 <= node.lineno - 1 < len(lines) else ""
            _record(out, keys, kind="call", path=path, line=node.lineno, symbol=symbol, line_text=line_text)
        elif isinstance(node, ast.Attribute):
            keys, symbol = _resolve_attribute(node, bindings)
            if not keys:
                continue
            line_text = lines[node.lineno - 1] if 0 <= node.lineno - 1 < len(lines) else ""
            _record(out, keys, kind="attribute", path=path, line=node.lineno, symbol=symbol, line_text=line_text)


def _resolve_call(node: ast.Call, bindings: _BindingMap) -> tuple[set[str], str | None]:
    func = node.func
    if isinstance(func, ast.Name):
        keys = bindings.aliases.get(func.id)
        if keys:
            return set(keys), func.id
    if isinstance(func, ast.Attribute):
        chain = _attribute_chain(func)
        if chain:
            head, _, _ = chain.partition(".")
            keys = bindings.aliases.get(head)
            if keys:
                return set(keys), chain
    return set(), None


def _resolve_attribute(node: ast.Attribute, bindings: _BindingMap) -> tuple[set[str], str | None]:
    chain = _attribute_chain(node)
    if not chain:
        return set(), None
    head, _, _ = chain.partition(".")
    keys = bindings.aliases.get(head)
    if keys:
        return set(keys), chain
    return set(), None


def _attribute_chain(node: ast.AST) -> str:
    parts: list[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    else:
        return ""
    return ".".join(reversed(parts))


def _resolve_assigned_value(node: ast.AST | None, bindings: _BindingMap) -> tuple[set[str], str | None]:
    if node is None:
        return set(), None
    if isinstance(node, ast.Name):
        keys = bindings.aliases.get(node.id)
        if keys:
            return set(keys), node.id
        return set(), None
    if isinstance(node, ast.Attribute):
        return _resolve_attribute(node, bindings)
    return set(), None


def _assignment_targets(target: ast.AST) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        names: list[str] = []
        for item in target.elts:
            names.extend(_assignment_targets(item))
        return names
    return []


def _regex_fallback(
    *,
    path: str,
    lines: list[str],
    candidate_to_keys: dict[str, set[str]],
    bindings: _BindingMap,
    out: dict[str, list[StaticReachabilityEvidence]],
) -> None:
    del bindings
    for line_index, line in enumerate(lines, start=1):
        m = _REGEX_IMPORT.match(line)
        if m:
            module = m.group(1)
            alias = m.group(2)
            root = _split_root(module)
            keys = candidate_to_keys.get(root) or set()
            if keys:
                symbol = alias or module.split(".", 1)[0]
                _record(out, keys, kind="import", path=path, line=line_index, symbol=symbol, line_text=line)
            continue
        m = _REGEX_FROM.match(line)
        if m:
            module = m.group(1)
            tail = m.group(2)
            root = _split_root(module)
            keys = candidate_to_keys.get(root) or set()
            if not keys:
                continue
            for token in tail.split(","):
                cleaned = token.strip().split(" as ")[-1].strip()
                if cleaned and cleaned != "*":
                    _record(
                        out,
                        keys,
                        kind="from_import",
                        path=path,
                        line=line_index,
                        symbol=cleaned,
                        line_text=line,
                    )
