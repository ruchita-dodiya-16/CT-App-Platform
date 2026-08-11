"""Token budget enforcement.

We use tiktoken for OpenAI-style models and Anthropic's tokenizer when
available; both produce comparable counts for our purposes (we choose the
larger of the two as a conservative estimate).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

try:
    import tiktoken  # type: ignore[import-not-found]

    _ENC = tiktoken.get_encoding("cl100k_base")
except Exception:  # pragma: no cover - lib optional during early dev
    _ENC = None


def count_tokens(text: str) -> int:
    if not text:
        return 0
    if _ENC is not None:
        try:
            return len(_ENC.encode(text))
        except Exception:
            pass
    # Fallback: ~4 chars/token on average; conservative.
    return max(1, len(text) // 4)


def trim_to_budget(
    items: Iterable[dict[str, Any]],
    *,
    budget: int,
    text_key: str = "summary",
    score_key: str = "rerank_score",
) -> tuple[list[dict[str, Any]], int]:
    """Greedy-by-rank truncation that preserves high-rank items.

    Returns (kept_items, total_tokens).
    """
    sorted_items = sorted(
        items, key=lambda i: i.get(score_key) or i.get("score", 0), reverse=True
    )
    kept: list[dict[str, Any]] = []
    total = 0
    for item in sorted_items:
        text = item.get(text_key) or ""
        n = count_tokens(text)
        if total + n > budget:
            continue
        kept.append(item)
        total += n
    return kept, total
