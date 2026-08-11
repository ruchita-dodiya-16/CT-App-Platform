from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from .models import FixPatternMetadata, SecurityFinding, TextEdit


@dataclass(frozen=True)
class TransformContext:
    file_path: str
    finding: SecurityFinding
    language: str
    parsed_tree: Any | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TransformResult:
    edits: list[TextEdit]
    metadata: dict[str, Any] = field(default_factory=dict)


class LanguageHandler(ABC):
    language: str

    @abstractmethod
    def parse(self, code: str) -> Any | None:
        raise NotImplementedError

    @abstractmethod
    def syntax_valid(self, code: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def import_valid(self, code: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def semantic_valid(self, code: str) -> bool:
        raise NotImplementedError


class FixPattern(ABC):
    metadata: FixPatternMetadata

    @abstractmethod
    def supports_language(self, language: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def ast_match(self, context: TransformContext, code: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def regex_fallback_match(self, finding: SecurityFinding, code: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def transform(self, context: TransformContext, code: str) -> TransformResult:
        raise NotImplementedError
