"""Unit tests for confidence corroboration: 1 - prod(1-c_i)."""

from __future__ import annotations

import math

import pytest


def test_corroboration_combine_two_sources() -> None:
    pytest.importorskip("brain_core")
    from brain_core.confidence import combine

    assert math.isclose(combine(0.8, 0.6), 1 - (0.2 * 0.4), abs_tol=1e-9)


def test_corroboration_combine_clips_to_unit_interval() -> None:
    pytest.importorskip("brain_core")
    from brain_core.confidence import combine

    out = combine(0.0, 0.0)
    assert 0.0 <= out <= 1.0


def test_corroboration_combine_empty_returns_zero() -> None:
    pytest.importorskip("brain_core")
    from brain_core.confidence import combine

    assert combine() == 0.0
