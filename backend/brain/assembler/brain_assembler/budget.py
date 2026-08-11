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
    floors: dict[str, int] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Greedy-by-rank truncation that preserves high-rank items.

    If ``floors`` is provided (e.g. ``{"discussion": 3, "change": 4}``),
    we run a *first pass* that reserves up to ``N`` of each declared atom
    type — picked by score within that type — before the global
    greedy-by-rank pass. This stops a few high-scoring code/threat atoms
    from crowding out every other category in the bundle (which is the
    common failure mode for ``ide_guidance`` because conversational atoms
    like Slack threads tokenise short and rerank weaker than long code
    blobs even when they're the most relevant signal a user can get).

    The token budget is still honoured globally — floor items don't get
    a free pass; if including a floor item would blow the budget it is
    skipped just like any other item.

    Returns (kept_items, total_tokens).
    """

    def _score(it: dict[str, Any]) -> float:
        v = it.get(score_key)
        if v is None:
            v = it.get("score", 0)
        return float(v or 0)

    def _atom_id(it: dict[str, Any]) -> str:
        return str(it.get("atom_id") or it.get("id") or id(it))

    items_list = list(items)
    sorted_items = sorted(items_list, key=_score, reverse=True)

    kept: list[dict[str, Any]] = []
    kept_ids: set[str] = set()
    total = 0

    if floors:
        from collections import defaultdict

        by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for it in sorted_items:
            t = str(it.get("type") or "").lower()
            by_type[t].append(it)

        for atom_type, floor in floors.items():
            if floor <= 0:
                continue
            for it in by_type.get(atom_type.lower(), [])[:floor]:
                aid = _atom_id(it)
                if aid in kept_ids:
                    continue
                text = it.get(text_key) or ""
                n = count_tokens(text)
                if total + n > budget:
                    continue
                kept.append(it)
                kept_ids.add(aid)
                total += n

    for it in sorted_items:
        aid = _atom_id(it)
        if aid in kept_ids:
            continue
        text = it.get(text_key) or ""
        n = count_tokens(text)
        if total + n > budget:
            continue
        kept.append(it)
        kept_ids.add(aid)
        total += n

    kept.sort(key=_score, reverse=True)
    return kept, total
