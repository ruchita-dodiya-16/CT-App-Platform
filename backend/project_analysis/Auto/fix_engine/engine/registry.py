from __future__ import annotations

from ..core.interfaces import FixPattern


class FixPatternRegistry:
    def __init__(self) -> None:
        self._patterns: dict[str, FixPattern] = {}

    def register(self, pattern: FixPattern) -> None:
        self._patterns[pattern.metadata.id] = pattern

    def get(self, pattern_id: str) -> FixPattern | None:
        return self._patterns.get(pattern_id)

    def list_all(self) -> list[FixPattern]:
        return list(self._patterns.values())

    def for_language(self, language: str) -> list[FixPattern]:
        return [pattern for pattern in self._patterns.values() if pattern.supports_language(language)]
