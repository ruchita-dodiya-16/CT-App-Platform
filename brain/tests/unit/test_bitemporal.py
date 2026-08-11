"""Unit tests for bitemporal supersession helper."""

from __future__ import annotations

import pytest


def test_supersede_marks_old_atom() -> None:
    pytest.importorskip("brain_core")
    from brain_core.time import supersede

    old = {"id": "a", "valid_to": None, "superseded_by": None}
    new = {"id": "b"}
    superseded = supersede(old, new, now_ms=12345)
    assert superseded["superseded_by"] == "b"
    assert superseded["valid_to"] == 12345
