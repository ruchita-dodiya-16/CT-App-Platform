from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from core.events.contract import UnifiedEventContract


def test_unified_event_contract_valid():
    """Test valid instantiation of the event contract."""
    event = UnifiedEventContract(
        category="pull_request",
        event_type="pull_request.opened",
        source="github",
        external_id="pr-123",
        timestamp=datetime.now(timezone.utc),
        metadata={"title": "Fix a generic bug", "author": "dev"},
        raw_payload={"action": "opened", "number": 123},
    )
    assert event.category == "pull_request"
    assert event.event_type == "pull_request.opened"
    assert event.source == "github"
    assert event.external_id == "pr-123"
    assert "title" in event.metadata
    assert event.raw_payload["number"] == 123


def test_unified_event_contract_missing_required():
    """Test that missing required fields raise Pydantic validation errors."""
    with pytest.raises(ValidationError) as exc_info:
        UnifiedEventContract(
            category="pull_request",
            source="azure_devops",
            # Missing event_type, external_id, timestamp
        )
    errors = str(exc_info.value)
    assert "event_type" in errors
    assert "external_id" in errors
    assert "timestamp" in errors


def test_unified_event_contract_defaults():
    """Test default values for optional fields."""
    event = UnifiedEventContract(
        category="message",
        event_type="message.created",
        source="slack",
        external_id="ts-999",
        timestamp=datetime.now(timezone.utc),
        # Omit metadata and raw_payload
    )

    assert event.metadata == {}
    assert event.raw_payload is None
