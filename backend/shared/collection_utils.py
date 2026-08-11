"""Deep-merge dicts, chunk lists, flatten, and deduplicate."""

from __future__ import annotations

from typing import Any, Iterable, Sequence, TypeVar

T = TypeVar("T")


def deep_merge_dicts(base: dict, override: dict) -> dict:
    """Recursively merge *override* into *base* (non-mutating)."""
    merged = dict(base)
    for key, value in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = deep_merge_dicts(merged[key], value)
        else:
            merged[key] = value
    return merged


def chunk(items: Sequence[T], size: int) -> list[list[T]]:
    """Split *items* into sublists of at most *size* elements."""
    return [list(items[i : i + size]) for i in range(0, len(items), size)]


def flatten(nested: Iterable[Iterable[T]]) -> list[T]:
    """Flatten one level of nesting."""
    result: list[T] = []
    for sub in nested:
        result.extend(sub)
    return result


def deduplicate(items: Sequence[T]) -> list[T]:
    """Remove duplicates while preserving order."""
    seen: set[Any] = set()
    result: list[T] = []
    for item in items:
        key = item if isinstance(item, (str, int, float, bool)) else id(item)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def pick(d: dict, keys: Iterable[str]) -> dict:
    """Return a new dict containing only *keys* present in *d*."""
    return {k: d[k] for k in keys if k in d}


def omit(d: dict, keys: Iterable[str]) -> dict:
    """Return a new dict without *keys*."""
    exclude = set(keys)
    return {k: v for k, v in d.items() if k not in exclude}
