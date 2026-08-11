"""Multi-source corroboration math.

`combine(c1, c2, ..., cN) = 1 - ∏(1 - c_i)`

Plus per-source trust priors so a deterministic AST source carries more weight
than an LLM-derived hint at equal raw confidence.
"""

from __future__ import annotations

from collections.abc import Iterable
from math import prod

from brain_core.errors import CorroborationError

# Per-source trust priors. Multiplied with raw confidence before combining.
# Deterministic > public feed > LLM, per V1 §8d.3 #5.
SOURCE_PRIORS: dict[str, float] = {
    "tree-sitter": 1.0,
    "semgrep": 0.95,
    "ast": 1.0,
    "regex": 0.9,
    "deterministic": 1.0,
    "external_feed": 0.95,
    "nvd": 0.95,
    "ghsa": 0.95,
    "osv": 0.9,
    "cisa-kev": 0.98,
    "epss": 0.9,
    "mitre": 0.95,
    "owasp": 0.9,
    "human": 1.0,
    "embedding": 0.7,
    "llm": 0.6,
    "llm-critic-passed": 0.85,
    "github-webhook": 0.95,
    "ado-webhook": 0.95,
    "slack-webhook": 0.85,
    "ide-hook": 0.9,
}


def apply_source_prior(confidence: float, source: str) -> float:
    """Multiply raw confidence by the source prior. Clamped to [0,1]."""
    if not 0.0 <= confidence <= 1.0:
        raise CorroborationError(f"confidence out of range: {confidence}")
    prior = SOURCE_PRIORS.get(source.lower(), 0.7)
    return max(0.0, min(1.0, confidence * prior))


def combine(*confidences: float) -> float:
    """`1 - ∏(1 - c_i)`. Independent-source compounding."""
    if not confidences:
        raise CorroborationError("combine() requires at least one confidence value.")
    for c in confidences:
        if not 0.0 <= c <= 1.0:
            raise CorroborationError(f"confidence out of range: {c}")
    failure_prob = prod(1.0 - c for c in confidences)
    return 1.0 - failure_prob


def combine_with_priors(items: Iterable[tuple[float, str]]) -> float:
    """combine() but each (confidence, source) is first multiplied by its prior."""
    adjusted = [apply_source_prior(c, s) for c, s in items]
    if not adjusted:
        raise CorroborationError("combine_with_priors() requires at least one entry.")
    return combine(*adjusted)
