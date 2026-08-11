from __future__ import annotations

from ..core.interfaces import LanguageHandler
from ..core.models import ValidationResult


class ValidationEngine:
    def validate(self, language_handler: LanguageHandler, code: str) -> ValidationResult:
        syntax_ok = language_handler.syntax_valid(code)
        imports_ok = language_handler.import_valid(code)
        semantics_ok = language_handler.semantic_valid(code)
        details: list[str] = []
        if not syntax_ok:
            details.append("syntax validation failed")
        if not imports_ok:
            details.append("import validation failed")
        if not semantics_ok:
            details.append("semantic validation failed")
        return ValidationResult(
            syntax="pass" if syntax_ok else "fail",
            imports="pass" if imports_ok else "fail",
            semantics="pass" if semantics_ok else "fail",
            details=details,
        )
