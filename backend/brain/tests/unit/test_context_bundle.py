"""Unit tests for the new BrainContextBundle + envelope schemas (plan §2).

These tests are intentionally narrow — they exercise the typed
payload models and the bundle envelope without touching Brain
infrastructure. A later acceptance agent runs the full integration
test pass.

We test the **payload** models directly rather than constructing the
wrapping ``Atom`` class. The wrapping ``Atom`` round-trip is exercised
in ``test_core_atoms.py``; tripping the same ``BaseAtom._payload_typed``
behaviour twice adds no signal.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest


# ---------------------------------------------------------------------------
# AtomType enum surface
# ---------------------------------------------------------------------------


def test_atom_type_includes_new_strategy_doc_atoms() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.types import AtomType

    expected_new = {
        # Work
        "TICKET", "EPIC", "SPRINT", "OKR", "ROADMAP_ITEM",
        # Operations
        "DEPLOY", "RELEASE", "ROLLBACK", "CANARY", "BUILD_ARTIFACT",
        "CI_RUN", "RUNTIME_ERROR", "ALERT", "SLO_BUDGET", "PERFORMANCE",
        "CAPACITY", "FEATURE_FLAG", "POSTMORTEM", "RUNBOOK", "COST",
        "TIME_WINDOW", "ON_CALL",
        # Knowledge
        "DOCUMENT", "RFC", "ADR", "MEETING_DECISION", "PATTERN",
        "ANTIPATTERN", "LIBRARY_RECOMMENDATION",
        # Business
        "CUSTOMER", "CUSTOMER_IMPACT", "COMMITMENT", "BUSINESS_METRIC",
        # Risk
        "SECRET_LEAK", "LICENSE", "SBOM", "DATA_CLASSIFICATION", "POLICY_EXCEPTION",
        # Access
        "ACCESS_GRANT", "JIT_ACCESS", "PERMISSION_REQUEST",
        "LIVE_ACTIVITY", "PRESENCE",
        # Identity
        "EXPERTISE",
    }
    for name in expected_new:
        assert hasattr(AtomType, name), f"AtomType.{name} missing"


def test_atom_type_legacy_entries_still_present() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.types import AtomType

    for legacy in ("CODE", "FUNCTION", "THREAT", "POLICY", "CHANGE", "INCIDENT"):
        assert hasattr(AtomType, legacy), f"legacy AtomType.{legacy} removed"


# ---------------------------------------------------------------------------
# PersonPayload extension
# ---------------------------------------------------------------------------


def test_person_payload_has_ownership_and_expertise_fields() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.person import PersonPayload

    pp = PersonPayload(
        handle="alice",
        ownership_tags=["repo:acme/web", "svc:auth"],
        expertise_domains=["auth.oauth", "billing.invoicing"],
    )
    assert pp.ownership_tags == ["repo:acme/web", "svc:auth"]
    assert pp.expertise_domains == ["auth.oauth", "billing.invoicing"]


def test_person_payload_back_compat_defaults_empty_lists() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.person import PersonPayload

    # Old call sites that don't pass the new fields must still validate.
    pp = PersonPayload(handle="bob")
    assert pp.ownership_tags == []
    assert pp.expertise_domains == []


# ---------------------------------------------------------------------------
# New payload models — sample round-trips per group
# ---------------------------------------------------------------------------


def test_ticket_payload_round_trip() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.work import TicketPayload

    p = TicketPayload(
        external_id="ENG-1234",
        source="jira",
        title="Fix login redirect",
        status="in_progress",
        labels=["auth", "frontend"],
        priority="high",
    )
    assert p.external_id == "ENG-1234"
    assert p.status == "in_progress"
    assert p.labels == ["auth", "frontend"]
    assert p.assignee is None  # default


def test_ticket_payload_rejects_unknown_status() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.work import TicketPayload
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TicketPayload(external_id="x", title="t", status="quantum")  # type: ignore[arg-type]


def test_deploy_payload_validates_state_literal() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.ops import DeployPayload
    from pydantic import ValidationError

    p = DeployPayload(
        external_id="1234",
        source="github",
        environment="production",
        state="success",
        repo="acme/web",
    )
    assert p.state == "success"

    with pytest.raises(ValidationError):
        DeployPayload(
            external_id="1234",
            source="github",
            environment="production",
            state="banana",  # type: ignore[arg-type]
        )


def test_adr_payload_minimum_fields() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.knowledge import AdrPayload

    p = AdrPayload(
        adr_id="ADR-023",
        title="Forbid raw SQL",
        summary="All queries must go through the ORM.",
        status="accepted",
        linked_files_glob=["app/**/*.py"],
    )
    assert p.adr_id == "ADR-023"
    assert p.status == "accepted"
    assert "app/**/*.py" in p.linked_files_glob


def test_secret_leak_payload_required_fields() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.risk import SecretLeakPayload

    p = SecretLeakPayload(
        secret_kind="aws_access_key",
        severity="critical",
        repo="acme/web",
        path="config/prod.yaml",
        detector="gitguardian",
        detected_at="2026-05-27T07:31:14Z",
        masked_value="AKIA...REDACTED",
    )
    assert p.secret_kind == "aws_access_key"
    assert p.severity == "critical"


def test_access_grant_payload_required_fields() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.access import AccessGrantPayload

    p = AccessGrantPayload(
        principal="alice",
        resource_kind="repo",
        resource_id="acme/web",
        permission_level="write",
        granted_at="2026-05-27T07:31:14Z",
        source="platform_acl",
    )
    assert p.principal == "alice"
    assert p.permission_level == "write"


def test_customer_payload_rejects_negative_arr() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.business import CustomerPayload
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        CustomerPayload(
            external_id="acct_42",
            name="Acme",
            arr_usd=-1.0,
        )


def test_runtime_error_payload_defaults() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.ops import RuntimeErrorPayload

    p = RuntimeErrorPayload(
        fingerprint="sentry:abc123",
        title="ZeroDivisionError",
    )
    assert p.event_count == 1
    assert p.severity == "high"
    assert p.source == "sentry"


def test_live_activity_payload_defaults() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms.access import LiveActivityPayload

    p = LiveActivityPayload(
        actor="alice",
        target_kind="file",
        target_id="app/api.py",
        started_at="2026-05-27T07:31:14Z",
        expires_at="2026-05-27T08:01:14Z",
    )
    assert p.activity == "editing"
    assert p.surface == "ide"


# ---------------------------------------------------------------------------
# BrainContextBundle envelope
# ---------------------------------------------------------------------------


def test_bundle_empty_factory_round_trip() -> None:
    pytest.importorskip("brain_core")
    from brain_core.bundle import BrainContextBundle, BundleSlice

    bundle = BrainContextBundle.empty(
        strategy="ide_guidance",
        org_id=7,
        slices=[BundleSlice.WORK, BundleSlice.SECURITY],
    )
    envelope = bundle.to_envelope()
    assert envelope["strategy"] == "ide_guidance"
    assert envelope["org_id"] == 7
    assert envelope["slices"] == ["work", "security"]
    assert envelope["work"] == {
        "changes": [],
        "tickets": [],
        "epics": [],
        "sprints": [],
        "okrs": [],
        "roadmap_items": [],
    }
    assert bundle.is_empty()
    assert envelope["security"]["secret_leaks"] == []


def test_bundle_populates_typed_blocks() -> None:
    pytest.importorskip("brain_core")
    from brain_core.bundle import (
        BrainContextBundle,
        BundleSlice,
        WorkBlock,
    )

    bundle = BrainContextBundle(
        strategy="pr_review",
        org_id=7,
        slices=[BundleSlice.WORK, BundleSlice.HISTORY],
        work=WorkBlock(
            tickets=[{"id": "tkt_1", "title": "Fix login"}],
        ),
    )
    bundle = bundle.model_copy(
        update={
            "history": bundle.history.model_copy(
                update={"adrs": [{"id": "adr_1", "adr_id": "ADR-023"}]}
            )
        }
    )
    assert not bundle.work.is_empty()
    assert not bundle.history.is_empty()
    assert bundle.work.tickets[0]["title"] == "Fix login"
    assert bundle.block(BundleSlice.HISTORY).adrs[0]["adr_id"] == "ADR-023"


def test_bundle_from_envelope_back_compat() -> None:
    pytest.importorskip("brain_core")
    from brain_core.bundle import BrainContextBundle

    # None / empty envelope produces an empty bundle (old callers).
    assert BrainContextBundle.from_envelope(None).is_empty()
    assert BrainContextBundle.from_envelope({}).is_empty()

    # Partial envelope (only one block set) parses cleanly.
    partial = {
        "strategy": "change_view",
        "org_id": 7,
        "work": {"changes": [{"id": "chg_1"}]},
    }
    bundle = BrainContextBundle.from_envelope(partial)
    assert bundle.strategy == "change_view"
    assert bundle.work.changes[0]["id"] == "chg_1"
    assert bundle.security.is_empty()


def test_bundle_slice_enum_all_returns_seven_blocks() -> None:
    pytest.importorskip("brain_core")
    from brain_core.bundle import BundleSlice

    all_slices = BundleSlice.all()
    assert len(all_slices) == 7
    assert BundleSlice.WORK in all_slices
    assert BundleSlice.COMPLIANCE in all_slices


# ---------------------------------------------------------------------------
# Envelope schemas + validator (producer side)
# ---------------------------------------------------------------------------


_BRAIN_ROOT = Path(__file__).resolve().parents[2]  # backend/brain
_SCHEMAS_DIR = _BRAIN_ROOT / "extractors" / "_framework" / "schemas"


def test_envelope_schemas_exist_for_every_raw_topic() -> None:
    if not _SCHEMAS_DIR.exists():
        pytest.skip(f"schemas dir not present at {_SCHEMAS_DIR}")
    expected_topics = {
        "_base",
        "raw.git",
        "raw.ado",
        "raw.ide",
        "raw.pa",
        "raw.chat",
        "raw.ticket",
        "raw.docs",
        "raw.runtime",
        "raw.scan",
        "raw.intel",
        "raw.governance",
        "raw.customer",
        "raw.cloud_audit",
        "raw.infra",
        "raw.generic",
    }
    present = {p.stem for p in _SCHEMAS_DIR.glob("*.json")}
    missing = expected_topics - present
    assert not missing, f"missing envelope schemas: {sorted(missing)}"


def test_envelope_schemas_are_valid_json() -> None:
    if not _SCHEMAS_DIR.exists():
        pytest.skip(f"schemas dir not present at {_SCHEMAS_DIR}")
    for path in _SCHEMAS_DIR.glob("*.json"):
        data: Any = json.loads(path.read_text("utf-8"))
        assert isinstance(data, dict), f"{path.name} is not a JSON object"
        # Every per-topic schema (other than _base) must extend _base.json.
        if path.stem != "_base":
            allof = data.get("allOf") or []
            refs = [item.get("$ref") for item in allof if isinstance(item, dict)]
            assert "./_base.json" in refs, (
                f"{path.name} does not $ref _base.json — every raw.* schema must"
            )


def test_envelope_validator_rejects_missing_required_fields() -> None:
    pytest.importorskip("jsonschema")
    pytest.importorskip("brain_core")
    from extractors._framework.envelope_validator import validate_envelope  # type: ignore[import-not-found]

    bad = {"org_id": 1}  # missing kind, event_time, actor, repo, payload
    errs = validate_envelope("raw.ticket", bad)
    assert errs, "validator should reject envelope missing required fields"
    assert any("kind" in e or "required" in e.lower() for e in errs)


def test_envelope_validator_accepts_minimal_ticket_envelope() -> None:
    pytest.importorskip("jsonschema")
    pytest.importorskip("brain_core")
    from extractors._framework.envelope_validator import validate_envelope  # type: ignore[import-not-found]

    good = {
        "org_id": 7,
        "kind": "ticket_created",
        "event_time": "2026-05-27T07:31:14.123Z",
        "actor": "alice",
        "repo": "",
        "source": "jira",
        "external_id": "ENG-1234",
        "payload": {
            "title": "Fix login redirect",
            "status": "open",
            "labels": ["frontend"],
        },
    }
    assert validate_envelope("raw.ticket", good) == []
