"""Brain proactive notification router unit tests (plan §4.6)."""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.notifications.brain_proactive import (
    AtomEvent,
    BrainProactiveRouter,
)


def _flags(**over):
    base = {
        "proactive": True,
        "proactive_threat_critical": True,
        "proactive_incident_channel": True,
        "proactive_change_blocked": True,
        "proactive_ticket_p0": True,
        "proactive_commitment_expiry": True,
        "proactive_policy_updated": True,
        "proactive_meeting_override": True,
    }
    base.update(over)
    return SimpleNamespace(**base)


@pytest.fixture(autouse=True)
def _stub_redis_dedupe():
    """Disable dedupe for the test by stubbing redis to always-allow."""
    with patch(
        "services.notifications.brain_proactive._was_recently_sent",
        return_value=False,
    ):
        yield


@pytest.fixture
def fake_chat():
    """Stub ChatIntegrationService.send_message + send_notification."""
    fake = MagicMock()
    fake.send_message = AsyncMock(return_value={"ok": True})
    fake.send_notification = AsyncMock(return_value={"ok": True})
    with patch.dict(
        sys.modules,
        {"services.chat_integration_service": MagicMock(ChatIntegrationService=fake)},
    ):
        yield fake


@pytest.mark.asyncio
async def test_threat_critical_notifies_owner(fake_chat):
    router = BrainProactiveRouter()
    event = AtomEvent(
        org_id=1,
        atom_type="ThreatAtom",
        atom_id="t1",
        payload={"title": "RCE in upload", "owner": {"slack_id": "U1"}},
        transition="severity_critical",
    )
    with patch("services.brain_bridge.flags", _flags()):
        res = await router.dispatch(event)
    assert res == {"ok": True}
    fake_chat.send_message.assert_called_once()
    args = fake_chat.send_message.call_args
    assert args[0][1] == "U1"
    assert "RCE in upload" in args[0][2]


@pytest.mark.asyncio
async def test_proactive_off_returns_skipped(fake_chat):
    router = BrainProactiveRouter()
    event = AtomEvent(
        org_id=1,
        atom_type="ThreatAtom",
        atom_id="t1",
        payload={"title": "x"},
        transition="severity_critical",
    )
    with patch("services.brain_bridge.flags", _flags(proactive=False)):
        res = await router.dispatch(event)
    assert res == {"status": "skipped", "reason": "proactive_off"}
    fake_chat.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_per_trigger_flag_off_skips(fake_chat):
    router = BrainProactiveRouter()
    event = AtomEvent(
        org_id=1,
        atom_type="TicketAtom",
        atom_id="t1",
        payload={"key": "P-1", "owner": {"slack_id": "U2"}},
        transition="priority_p0",
    )
    with patch(
        "services.brain_bridge.flags",
        _flags(proactive_ticket_p0=False),
    ):
        res = await router.dispatch(event)
    assert (res or {}).get("status") == "skipped"
    fake_chat.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_unknown_trigger_is_noop(fake_chat):
    router = BrainProactiveRouter()
    event = AtomEvent(
        org_id=1,
        atom_type="MysteryAtom",
        atom_id="m1",
        payload={},
        transition="anything",
    )
    with patch("services.brain_bridge.flags", _flags()):
        res = await router.dispatch(event)
    assert res is None
    fake_chat.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_dedupe_blocks_duplicate_sends(fake_chat):
    router = BrainProactiveRouter()
    event = AtomEvent(
        org_id=1,
        atom_type="ChangeAtom",
        atom_id="c1",
        payload={"change_id": "c1", "author": {"slack_id": "U7"}},
        transition="status:blocked->ready",
    )
    # First send goes through, second is short-circuited by dedupe.
    with patch("services.brain_bridge.flags", _flags()):
        # Re-patch the dedupe stub locally to flip to "recently sent" on
        # the second call.
        with patch(
            "services.notifications.brain_proactive._was_recently_sent",
            side_effect=[False, True],
        ):
            first = await router.dispatch(event)
            second = await router.dispatch(event)
    assert first == {"ok": True}
    assert second.get("status") == "deduped"
    assert fake_chat.send_message.call_count == 1


@pytest.mark.asyncio
async def test_policy_updated_fans_out_to_pr_owners(fake_chat):
    router = BrainProactiveRouter()
    event = AtomEvent(
        org_id=2,
        atom_type="PolicyAtom",
        atom_id="p1",
        payload={
            "title": "Tighten auth",
            "scope_pr_owners": [
                {"slack_id": "U1"},
                {"slack_id": "U2"},
                {"slack_id": None},  # silently dropped
            ],
        },
        transition="updated",
    )
    with patch("services.brain_bridge.flags", _flags()):
        res = await router.dispatch(event)
    assert (res or {}).get("delivered") == 2
    assert fake_chat.send_message.call_count == 2
