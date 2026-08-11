"""Unit tests for the assembler token-budget truncator."""

from __future__ import annotations

import pytest


def test_budget_truncates_low_rank_first() -> None:
    pytest.importorskip("brain_assembler.budget")
    from brain_assembler.budget import fit_to_budget

    items = [
        {"atom_id": "high", "score": 0.95, "text": "x" * 4000},
        {"atom_id": "mid", "score": 0.6, "text": "y" * 4000},
        {"atom_id": "low", "score": 0.1, "text": "z" * 4000},
    ]
    kept = fit_to_budget(items, max_tokens=2000, model="gpt-4o-mini")
    assert kept[0]["atom_id"] == "high"
    assert "low" not in {k["atom_id"] for k in kept}
