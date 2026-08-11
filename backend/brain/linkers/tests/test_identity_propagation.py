from unittest.mock import MagicMock

from database.models.integration_models import WebhookEvent
from services.brain_bridge.identity import resolve_change_identity
from services.brain_bridge.service import build_envelope


def create_webhook_event(**kwargs):
    event = WebhookEvent()
    event.id = 123
    event.org_id = 1
    event.source = "github"
    event.category = "pull_request"
    event.event_type = "opened"
    event.raw_payload = kwargs.get("raw_payload", {})
    event.metadata_payload = kwargs.get("metadata", {})
    return event


def test_resolve_change_identity_all_fields():
    webhook = create_webhook_event(
        raw_payload={"pull_request": {"number": 42, "head": {"ref": "feature", "sha": "abc1234"}, "merged": False}},
        metadata={"repo_full_name": "org/repo"}
    )
    contract = {}

    def mock_session_factory():
        class MockSession:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def query(self, *args):
                class MockQuery:
                    def join(self, *args): return self
                    def filter(self, *args): return self
                    def order_by(self, *args): return self
                    def all(self):
                        # Return lowest project_id first
                        return [(10, 5), (15, 5)]
                return MockQuery()
        return MockSession()

    identity = resolve_change_identity(webhook, contract, session_factory=mock_session_factory)
    assert identity.change_id is not None
    assert identity.project_id == 10
    assert identity.repo_full_name == "org/repo"
    assert identity.pr_number == 42
    assert identity.branch == "feature"
    assert identity.head_sha == "abc1234"
    assert identity.change_status == "open"
    assert identity.project_resolution == {"strategy": "lowest_project_id", "repo_id": 5, "candidates": [10, 15]}


def test_build_envelope_stamps_fields():
    webhook = create_webhook_event(
        raw_payload={"pull_request": {"number": 42, "head": {"ref": "feature", "sha": "abc1234"}, "merged": False}},
        metadata={"repo_full_name": "org/repo"}
    )
    contract = {"metadata": {"some_field": "val"}}

    # Mock identity resolve logic to return deterministic mock fields
    import services.brain_bridge.service
    original_resolve = services.brain_bridge.service.resolve_change_identity

    def mock_resolve(*args, **kwargs):
        from services.brain_bridge.identity import ChangeIdentity
        return ChangeIdentity(
            change_id="chg_pr_1234567890abcdef1234",
            project_id=10,
            repo_full_name="org/repo",
            pr_number=42,
            branch="feature",
            head_sha="abc1234",
            change_status="open",
            project_resolution={"strategy": "lowest_project_id", "repo_id": 5, "candidates": [10, 15]},
        )

    services.brain_bridge.service.resolve_change_identity = mock_resolve
    try:
        envelope = build_envelope(webhook, contract)
        meta = envelope.event.metadata
        assert meta["some_field"] == "val"
        assert meta["change_id"] == "chg_pr_1234567890abcdef1234"
        assert meta["project_id"] == 10
        assert meta["repo_full_name"] == "org/repo"
        assert meta["pr_number"] == 42
        assert meta["branch"] == "feature"
        assert meta["head_sha"] == "abc1234"
        assert meta["change_status"] == "open"
        assert meta["project_resolution"] == {"strategy": "lowest_project_id", "repo_id": 5, "candidates": [10, 15]}
    finally:
        services.brain_bridge.service.resolve_change_identity = original_resolve
