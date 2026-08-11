"""OrgSlackChannelService unit tests (plan §4.6)."""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.org_slack_channels_service import OrgSlackChannelService


def setup_function(_func):
    OrgSlackChannelService._cache.clear()


def test_no_rows_defaults_allow_all():
    OrgSlackChannelService._seed_cache_for_tests(org_id=1)
    assert OrgSlackChannelService.is_allowed(org_id=1, channel_id="C1") is True
    assert OrgSlackChannelService.is_allowed(org_id=1, channel_id="C999") is True


def test_include_mode_only_allows_listed():
    OrgSlackChannelService._seed_cache_for_tests(
        org_id=2, include=("C1", "C2")
    )
    assert OrgSlackChannelService.is_allowed(org_id=2, channel_id="C1") is True
    assert OrgSlackChannelService.is_allowed(org_id=2, channel_id="C2") is True
    assert OrgSlackChannelService.is_allowed(org_id=2, channel_id="C3") is False


def test_exclude_mode_only_blocks_listed():
    OrgSlackChannelService._seed_cache_for_tests(org_id=3, exclude=("C9",))
    assert OrgSlackChannelService.is_allowed(org_id=3, channel_id="C9") is False
    assert OrgSlackChannelService.is_allowed(org_id=3, channel_id="C1") is True


def test_include_wins_over_exclude_when_both_present():
    OrgSlackChannelService._seed_cache_for_tests(
        org_id=4, include=("C1",), exclude=("C2",)
    )
    # C1 is in include → allowed.
    assert OrgSlackChannelService.is_allowed(org_id=4, channel_id="C1") is True
    # C2 is not in include → blocked (include is most-restrictive).
    assert OrgSlackChannelService.is_allowed(org_id=4, channel_id="C2") is False
    # Unknown C3 → blocked because include is active.
    assert OrgSlackChannelService.is_allowed(org_id=4, channel_id="C3") is False


def test_empty_channel_id_blocked():
    OrgSlackChannelService._seed_cache_for_tests(org_id=5)
    assert OrgSlackChannelService.is_allowed(org_id=5, channel_id="") is False


def test_opted_in_channels_returns_include_only():
    OrgSlackChannelService._seed_cache_for_tests(
        org_id=6, include=("Cz", "Ca"), exclude=("Cn",)
    )
    assert OrgSlackChannelService.opted_in_channels(org_id=6) == ["Ca", "Cz"]
