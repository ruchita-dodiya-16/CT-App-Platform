from __future__ import annotations

from typing import Any

from ..core.interfaces import TransformContext
from ..core.models import FixExecutionResult, SecurityFinding, TierHint, ValidationResult
from ..languages import JavaScriptHandler, PythonHandler, TypeScriptHandler
from ..patterns import (
    HardcodedConfigPattern,
    HardcodedSecretPattern,
    InsecureTokenStoragePattern,
    MissingAuthCheckPattern,
    WildcardCorsPattern,
)
from ..validators import ValidationEngine
from .matcher import DeterministicMatcher
from .registry import FixPatternRegistry
from .transformer import TransformationEngine


class DeterministicFixEngine:
    def __init__(self) -> None:
        self.registry = FixPatternRegistry()
        self.matcher = DeterministicMatcher(self.registry)
        self.transformer = TransformationEngine()
        self.validator = ValidationEngine()
        self.language_handlers = {
            "python": PythonHandler(),
            "javascript": JavaScriptHandler(),
            "typescript": TypeScriptHandler(),
        }
        self._register_defaults()

    def _register_defaults(self) -> None:
        for pattern in (
            HardcodedSecretPattern(),
            WildcardCorsPattern(),
            MissingAuthCheckPattern(),
            HardcodedConfigPattern(),
            InsecureTokenStoragePattern(),
        ):
            self.registry.register(pattern)

    def execute(self, finding_payload: dict[str, Any], code: str, file_path: str) -> dict[str, Any]:
        finding = SecurityFinding.from_dict(finding_payload)
        language = self._language_from_file(file_path)
        handler = self.language_handlers.get(language)
        if handler is None:
            return self._empty_result(language)

        parsed_tree = handler.parse(code)
        match = self.matcher.find_best_match(finding=finding, language=language, code=code, parsed_tree=parsed_tree)
        if match is None:
            return self._empty_result(language)
        pattern = self.registry.get(match.pattern_id)
        if pattern is None:
            return self._empty_result(language)

        context = TransformContext(
            file_path=file_path,
            finding=finding,
            language=language,
            parsed_tree=parsed_tree,
        )
        updated_code, patch = self.transformer.apply(pattern=pattern, context=context, code=code)
        validation = self.validator.validate(handler, updated_code)
        result = FixExecutionResult(
            pattern_id=pattern.metadata.id,
            language=language,
            patch=patch,
            confidence=match.confidence,
            validation=validation,
            tier=match.tier,
        )
        return result.to_dict()

    def _language_from_file(self, file_path: str) -> str:
        if file_path.endswith(".py"):
            return "python"
        if file_path.endswith(".ts") or file_path.endswith(".tsx"):
            return "typescript"
        if file_path.endswith(".js") or file_path.endswith(".jsx"):
            return "javascript"
        return "unknown"

    @staticmethod
    def _empty_result(language: str) -> dict[str, Any]:
        return FixExecutionResult(
            pattern_id="",
            language=language,
            patch="",
            confidence=0.0,
            validation=ValidationResult(syntax="fail", imports="fail", semantics="fail"),
            tier=TierHint.TIER_3,
        ).to_dict()
