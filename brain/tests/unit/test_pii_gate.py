"""Unit tests for the extractor PII gate (Presidio + custom rules)."""

from __future__ import annotations

import pytest


def test_pii_gate_redacts_email() -> None:
    pytest.importorskip("extractors._framework.pii_gate")
    from extractors._framework.pii_gate import scrub

    text = "contact alice@example.com for details"
    out = scrub(text)
    assert "alice@example.com" not in out


def test_pii_gate_passes_clean_text() -> None:
    pytest.importorskip("extractors._framework.pii_gate")
    from extractors._framework.pii_gate import scrub

    text = "deploy to staging at 10:00"
    assert scrub(text) == text
