from __future__ import annotations

import re

from ..core.interfaces import TransformContext, TransformResult
from ..core.models import FixPatternMetadata, TextEdit, TierHint
from .base_pattern import BaseFixPattern


class InsecureTokenStoragePattern(BaseFixPattern):
    metadata = FixPatternMetadata(
        id="localstorage-token-to-secure-cookie",
        supported_languages=("javascript", "typescript"),
        confidence_score=0.84,
        tier_hint=TierHint.TIER_3,
        title_keywords=("token", "localstorage", "httponly", "cookie"),
        archetypes=("client_storage_exposure", "token_exposure"),
        evidence_regexes=(r"localStorage\.setItem\(\s*['\"]token['\"]",),
    )

    def ast_match(self, context: TransformContext, code: str) -> bool:
        return bool(re.search(r"localStorage\.setItem\(\s*['\"]token['\"]", code))

    def transform(self, context: TransformContext, code: str) -> TransformResult:
        edits: list[TextEdit] = []
        for match in re.finditer(
            r"localStorage\.setItem\(\s*['\"]token['\"]\s*,\s*(?P<token>[^)]+)\)",
            code,
            flags=re.MULTILINE,
        ):
            replacement = f'setSecureCookie("token", {match.group("token").strip()})'
            edits.append(TextEdit(start=match.start(), end=match.end(), replacement=replacement))
        if edits and "setSecureCookie" not in code:
            edits.append(
                TextEdit(
                    start=0,
                    end=0,
                    replacement='import { setSecureCookie } from "./security/cookies";\n',
                )
            )
        return TransformResult(
            edits=edits,
            metadata={"partial_fix_note": "httpOnly cookie write requires server-side endpoint support"},
        )
