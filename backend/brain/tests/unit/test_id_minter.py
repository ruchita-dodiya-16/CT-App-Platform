"""Unit tests for change_correlator id minter."""

from __future__ import annotations

import re

import pytest


def test_mint_change_id_format() -> None:
    pytest.importorskip("extractors.change_correlator.id_minter")
    from extractors.change_correlator.id_minter import is_change_id, mint_change_id

    cid = mint_change_id()
    assert cid.startswith("chg_")
    assert is_change_id(cid)
    assert re.match(r"^chg_[0-9A-HJKMNP-TV-Z]{26}$", cid, re.IGNORECASE)


def test_demo_change_id_accepted() -> None:
    from extractors.change_correlator.id_minter import is_change_id

    assert is_change_id("chg_8a2f")
