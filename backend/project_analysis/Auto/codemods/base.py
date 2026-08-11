from __future__ import annotations

import difflib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PatchResult:
    original_code: str
    modified_code: str
    diff: str
    success: bool
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseCodemod(ABC):
    @abstractmethod
    def apply_fix(self, file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
        raise NotImplementedError


def to_unified_diff(original: str, modified: str, file_path: str) -> str:
    return "\n".join(
        difflib.unified_diff(
            original.splitlines(),
            modified.splitlines(),
            fromfile=f"a/{file_path}",
            tofile=f"b/{file_path}",
            lineterm="",
            n=3,
        )
    )


def read_source(file_path: Path) -> str:
    return file_path.read_text(encoding="utf-8")
