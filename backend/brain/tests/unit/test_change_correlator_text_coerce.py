"""Regression: Kafka-decoded fragments may arrive as bytes / memoryview."""

from __future__ import annotations

import pytest


def test_extract_change_id_from_bytes_pr_body() -> None:
    pytest.importorskip("extractors.change_correlator.correlator")
    from extractors.change_correlator import correlator as mod

    marker = b"<!-- change-id: chg_frombytes123 -->"
    cid, conf = mod._extract_change_id_from_text(marker)
    assert cid == "chg_frombytes123"
    assert conf == 1.0


def test_pii_gate_scan_text_accepts_memoryview() -> None:
    pytest.importorskip("extractors._framework.pii_gate")
    from extractors._framework.pii_gate import PIIGate

    gate = PIIGate(extractor="unit_test", strict=False)
    out, _hits = gate.scan_text(memoryview(b"plain text payload"))
    assert out == "plain text payload"
