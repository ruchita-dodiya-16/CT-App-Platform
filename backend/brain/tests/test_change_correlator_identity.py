import pytest
from extractors._framework.base import ExtractorContext
from extractors.change_correlator.correlator import ChangeCorrelator


@pytest.mark.asyncio
async def test_correlator_stamps_identity_fields():
    correlator = ChangeCorrelator()
    ctx = ExtractorContext(org_id=1, pipeline_id="pipe1", event_id="evt1")
    raw = {
        "kind": "secure_intent",
        "source": "ide",
        "change_id": "ch_123",
        "project_id": 10,
        "repo_full_name": "org/repo",
        "pr_number": 42,
        "branch": "feature",
        "head_sha": "abc123",
        "change_status": "open",
    }
    result = await correlator.parse(raw, ctx)
    assert len(result.atoms) > 0
    change_atom = next(a for a in result.atoms if a["type"] == "change")
    payload = change_atom["payload"]
    
    assert payload["project_id"] == 10
    assert payload["repo_full_name"] == "org/repo"
    assert payload["pr_number"] == 42
    assert payload["branch"] == "feature"
    assert payload["head_sha"] == "abc123"
    assert payload["change_status"] == "open"


@pytest.mark.asyncio
async def test_correlator_propagated_stamps_identity_fields():
    correlator = ChangeCorrelator()
    correlator._writer = None  # disable similarity match
    ctx = ExtractorContext(org_id=1, pipeline_id="pipe1", event_id="evt1")
    raw = {
        "kind": "github_pr",
        "project_id": 20,
        "repo_full_name": "org/repo2",
        "pr_number": 99,
        "branch": "main",
        "head_sha": "def456",
        "change_status": "merged",
        "body": "Fixes #123 Change-Id: ch_456" # provide change ID directly
    }
    result = await correlator.parse(raw, ctx)
    assert len(result.atoms) > 0
    change_atom = next(a for a in result.atoms if a["type"] == "change")
    payload = change_atom["payload"]
    
    assert change_atom["id"] == "ch_456"
    assert payload["project_id"] == 20
    assert payload["repo_full_name"] == "org/repo2"
    assert payload["pr_number"] == 99
    assert payload["branch"] == "main"
    assert payload["head_sha"] == "def456"
    assert payload["change_status"] == "merged"
