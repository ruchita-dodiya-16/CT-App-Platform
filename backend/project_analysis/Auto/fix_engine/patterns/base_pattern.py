from __future__ import annotations

import re
from abc import ABC

from ..core.interfaces import FixPattern, TransformContext
from ..core.models import FixPatternMetadata, SecurityFinding


class BaseFixPattern(FixPattern, ABC):
    metadata: FixPatternMetadata

    def supports_language(self, language: str) -> bool:
        return language in self.metadata.supported_languages

    def regex_fallback_match(self, finding: SecurityFinding, code: str) -> bool:
        if not self.metadata.evidence_regexes:
            return False
        haystack = f"{finding.evidence}\n{finding.title}\n{code}"
        return any(re.search(pattern, haystack, flags=re.IGNORECASE) for pattern in self.metadata.evidence_regexes)

    def ast_match(self, context: TransformContext, code: str) -> bool:
        # Most concrete patterns override this for language-specific AST checks.
        return self.regex_fallback_match(context.finding, code)
