"""In-memory virtual filesystem used by the graph indexer.

``secure_graph_review`` accepts files inline from the caller (MCP gateway ->
backend) rather than reading the repository from disk, so the entire indexer
is written against this small adapter instead of ``pathlib.Path``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

_SUPPORTED_SUFFIXES: tuple[str, ...] = (".py", ".js", ".mjs", ".cjs", ".ts", ".tsx")


def _normalize(rel: str) -> str:
    rel = rel.replace("\\", "/").lstrip("./")
    while "//" in rel:
        rel = rel.replace("//", "/")
    return rel


@dataclass
class VirtualRepo:
    """Tiny read-only virtual filesystem keyed by posix relative path."""

    files: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_iter(cls, items: list[dict[str, str]]) -> "VirtualRepo":
        """Build a repo from ``[{path, content}, ...]`` entries.

        Entries with unsupported suffixes or empty paths are skipped so the
        indexer only ever sees source files.
        """
        files: dict[str, str] = {}
        for entry in items or []:
            path = _normalize(str(entry.get("path", "")))
            if not path:
                continue
            suffix_idx = path.rfind(".")
            if suffix_idx < 0 or path[suffix_idx:].lower() not in _SUPPORTED_SUFFIXES:
                continue
            files[path] = str(entry.get("content", ""))
        return cls(files=files)

    def exists(self, rel: str) -> bool:
        return _normalize(rel) in self.files

    def read(self, rel: str) -> str:
        return self.files[_normalize(rel)]

    def relpaths(self) -> set[str]:
        return set(self.files.keys())

    def by_suffix(self, suffixes: tuple[str, ...]) -> list[str]:
        out: list[str] = []
        for rel in self.files:
            idx = rel.rfind(".")
            if idx >= 0 and rel[idx:].lower() in suffixes:
                out.append(rel)
        return sorted(out, key=str.lower)
