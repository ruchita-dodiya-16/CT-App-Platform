"""Structured errors for finding ingest."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class IngestError(Exception):
    """Base error for the ingest layer."""

    source: str
    message: str
    path: str = ""
    detail: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        parts = [f"[{self.source}]"]
        if self.path:
            parts.append(self.path)
        parts.append(self.message)
        return " ".join(parts)


@dataclass(frozen=True)
class ParseError(IngestError):
    """Raised when a scanner output file cannot be parsed."""

    line: int | None = None
    column: int | None = None
