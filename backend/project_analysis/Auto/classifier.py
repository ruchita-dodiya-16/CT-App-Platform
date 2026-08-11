from __future__ import annotations

from .models import FixPattern
from .registry import get_pattern_for_finding


class FindingClassifier:
    """Deterministic finding-to-pattern classifier."""

    def classify(self, finding: dict) -> FixPattern | None:
        return get_pattern_for_finding(finding)
