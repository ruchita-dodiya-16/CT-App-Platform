from __future__ import annotations

import re

from ..core.interfaces import FixPattern, TransformContext
from ..core.models import PatternMatch, SecurityFinding
from .registry import FixPatternRegistry


class DeterministicMatcher:
    def __init__(self, registry: FixPatternRegistry) -> None:
        self.registry = registry

    def find_best_match(
        self, finding: SecurityFinding, language: str, code: str, parsed_tree: object | None
    ) -> PatternMatch | None:
        candidates: list[PatternMatch] = []
        for pattern in self.registry.for_language(language):
            context = TransformContext(
                file_path=finding.locations[0].file if finding.locations else "",
                finding=finding,
                language=language,
                parsed_tree=parsed_tree,
            )
            score = self._score_pattern(pattern, finding, context, code)
            if score <= 0:
                continue
            candidates.append(
                PatternMatch(
                    pattern_id=pattern.metadata.id,
                    language=language,
                    confidence=pattern.metadata.confidence_score,
                    score=score,
                    tier=pattern.metadata.tier_hint,
                )
            )
        if not candidates:
            return None
        return max(candidates, key=lambda item: (item.score, item.confidence))

    def _score_pattern(
        self, pattern: FixPattern, finding: SecurityFinding, context: TransformContext, code: str
    ) -> float:
        meta = pattern.metadata
        score = 0.0
        if finding.archetype in meta.archetypes:
            score += 0.45

        title = finding.title.lower()
        keyword_hits = sum(1 for keyword in meta.title_keywords if keyword.lower() in title)
        if meta.title_keywords:
            score += 0.25 * (keyword_hits / len(meta.title_keywords))

        evidence_hits = 0
        for pattern_regex in meta.evidence_regexes:
            if re.search(pattern_regex, finding.evidence, flags=re.IGNORECASE):
                evidence_hits += 1
        if meta.evidence_regexes:
            score += 0.2 * (evidence_hits / len(meta.evidence_regexes))

        ast_bonus = 0.1 if pattern.ast_match(context, code) else 0.0
        regex_bonus = 0.05 if pattern.regex_fallback_match(finding, code) else 0.0
        score += max(ast_bonus, regex_bonus)
        return round(score, 4)
