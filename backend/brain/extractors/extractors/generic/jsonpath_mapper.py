"""JSONPath → atom field mapper.

We use a tiny safe subset (no Python expressions, no `.eval`). Backed by
`jsonpath-ng` which compiles AST upfront. The whitelist of operations is:
  - root `$`
  - field access `.<name>`
  - bracket access `[<int>]` or `[<str>]`
  - wildcard `*`
  - filter `[?(@.<name>==<literal>)]`

We refuse `..`, `script(...)`, and any function-call segment.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from jsonpath_ng.ext import parse  # type: ignore[import-untyped]

_FORBIDDEN = re.compile(r"(\.\.|`|script\(|\bfn\s*\(|\beval\s*\()", re.IGNORECASE)


def _check_safe(expr: str) -> None:
    if _FORBIDDEN.search(expr):
        raise ValueError(f"unsafe JSONPath expression: {expr!r}")


def select(payload: Any, expr: str) -> list[Any]:
    _check_safe(expr)
    matches = parse(expr).find(payload)
    return [m.value for m in matches]


def select_first(payload: Any, expr: str, default: Any = None) -> Any:
    out = select(payload, expr)
    return out[0] if out else default


def map_record(
    record: Any, mapping: Mapping[str, str], *, defaults: Mapping[str, Any] = {}
) -> dict[str, Any]:
    """Apply `{atom_field: jsonpath_expr}` to one upstream record."""
    out: dict[str, Any] = dict(defaults)
    for atom_field, expr in mapping.items():
        if not expr.startswith("$"):
            # Treat literal-ish (e.g. "literal:foo") as constant.
            if expr.startswith("literal:"):
                out[atom_field] = expr[len("literal:") :]
            else:
                out[atom_field] = expr
            continue
        out[atom_field] = select_first(record, expr)
    return out


def map_records(
    payload: Any, list_expr: str, mapping: Mapping[str, str]
) -> Iterable[dict[str, Any]]:
    for rec in select(payload, list_expr):
        yield map_record(rec, mapping)
