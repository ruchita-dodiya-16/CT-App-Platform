"""
Structured payloads for IDE hook integration.

``PreHookPayload`` captures the developer prompt and context before code generation.
``PostHookPayload`` captures the generated diff after code generation.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class FileContext:
    """Metadata about a file relevant to the hook event."""

    path: str
    language: str = ""
    repository: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PreHookPayload:
    """Normalized pre-generation hook input.

    Extends Phase 1's ``HookRequest`` with richer context for file-aware
    rule matching and downstream guidance.
    """

    user_prompt: str
    org_id: str
    project_id: str
    files: list[FileContext] = field(default_factory=list)
    repository: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_prompt": self.user_prompt,
            "org_id": self.org_id,
            "project_id": self.project_id,
            "files": [f.to_dict() for f in self.files],
            "repository": self.repository,
            "metadata": self.metadata,
        }

    @property
    def file_paths(self) -> list[str]:
        return [f.path for f in self.files if f.path]


@dataclass
class PostHookPayload:
    """Normalized post-generation hook input.

    Carries the code diff (unified format or raw text) plus the same
    org/project context needed for rule lookup.
    """

    diff: str
    org_id: str
    project_id: str
    intent_hint: str = ""
    files: list[FileContext] = field(default_factory=list)
    repository: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "diff": self.diff,
            "org_id": self.org_id,
            "project_id": self.project_id,
            "intent_hint": self.intent_hint,
            "files": [f.to_dict() for f in self.files],
            "repository": self.repository,
            "metadata": self.metadata,
        }

    @property
    def file_paths(self) -> list[str]:
        return [f.path for f in self.files if f.path]
