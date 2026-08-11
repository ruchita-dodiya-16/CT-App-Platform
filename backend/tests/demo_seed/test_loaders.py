"""
Fixture validation tests for the demo_seed package.

These tests validate YAML fixture structure without requiring a database
connection.  They are designed to be fast and runnable in any CI environment.

Integration tests (marked with @pytest.mark.integration) require a live DB
and should be run separately:
    pytest tests/demo_seed/ -m integration
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

# Ensure backend/ is on sys.path
_BACKEND = Path(__file__).parent.parent.parent
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from demo_seed.lib import loaders
from demo_seed.lib.builders import MODEL_RATES, compute_cost, det_uuid

# ── Fixture loading ───────────────────────────────────────────────────────────


class TestOrgNarrative:
    def test_loads_without_error(self):
        data = loaders.load_org_narrative()
        assert data is not None

    def test_has_company_section(self):
        data = loaders.load_org_narrative()
        assert "company" in data
        assert data["company"]["name"] == "ClosingDesk Inc."

    def test_has_initiatives(self):
        data = loaders.load_org_narrative()
        assert "initiatives" in data
        assert len(data["initiatives"]) >= 4

    def test_initiative_keys_are_jira_format(self):
        data = loaders.load_org_narrative()
        for init in data["initiatives"]:
            key = init["key"]
            assert "-" in key, f"Initiative key {key!r} must be JIRA format (e.g. LOAN-1842)"
            parts = key.split("-")
            assert len(parts) == 2
            assert parts[1].isdigit(), f"Initiative number part must be digits: {key!r}"


class TestDevelopers:
    def test_loads_without_error(self):
        devs = loaders.load_developers()
        assert len(devs) >= 6

    def test_all_have_required_fields(self):
        devs = loaders.load_developers()
        for dev in devs:
            assert "id" in dev
            assert "name" in dev
            assert "email" in dev
            assert "role" in dev

    def test_emails_have_closingdesk_domain(self):
        devs = loaders.load_developers()
        for dev in devs:
            assert "@closingdesk.io" in dev["email"], f"Dev {dev['id']}: email should use @closingdesk.io domain"

    def test_tier_profiles_valid(self):
        devs = loaders.load_developers()
        valid_tiers = {"healthy", "attention", "critical"}
        for dev in devs:
            if "tier_profile" in dev:
                assert dev["tier_profile"] in valid_tiers

    def test_all_three_tiers_represented(self):
        devs = loaders.load_developers()
        tiers = {d.get("tier_profile") for d in devs if "tier_profile" in d}
        assert "healthy" in tiers
        assert "attention" in tiers
        assert "critical" in tiers


class TestRepos:
    def test_loads_without_error(self):
        repos = loaders.load_repos()
        assert len(repos) >= 5

    def test_all_have_required_fields(self):
        repos = loaders.load_repos()
        for repo in repos:
            assert "id" in repo
            assert "name" in repo
            assert "full_name" in repo
            assert "language" in repo
            assert "primary_initiative" in repo

    def test_full_names_have_org_prefix(self):
        repos = loaders.load_repos()
        for repo in repos:
            assert "/" in repo["full_name"], f"repo {repo['id']}: full_name must be org/repo format"
            org, name = repo["full_name"].split("/", 1)
            assert org == "closingdesk", f"Expected org 'closingdesk', got {org!r}"

    def test_no_generic_names(self):
        repos = loaders.load_repos()
        banned = {"repo-1", "repo-2", "test-repo", "my-repo", "service"}
        for repo in repos:
            assert repo["name"] not in banned, f"Repo name {repo['name']!r} is too generic"


class TestSessions:
    @pytest.fixture(scope="class")
    def sessions(self):
        return loaders.load_sessions()

    def test_loads_without_error(self, sessions):
        assert len(sessions) >= 8

    def test_all_have_required_fields(self, sessions):
        for s in sessions:
            assert "id" in s
            assert "conversation_id" in s
            assert "developer_id" in s
            assert "repo_id" in s
            assert "tier" in s
            assert "started_at" in s
            assert "traces" in s

    def test_tiers_valid(self, sessions):
        for s in sessions:
            assert s["tier"] in ("healthy", "attention", "critical"), f"Session {s['id']}: unknown tier {s['tier']!r}"

    def test_three_tiers_present(self, sessions):
        tiers = {s["tier"] for s in sessions}
        assert "healthy" in tiers
        assert "attention" in tiers
        assert "critical" in tiers

    def test_conversation_ids_unique(self, sessions):
        conv_ids = [s["conversation_id"] for s in sessions]
        assert len(conv_ids) == len(set(conv_ids)), "Duplicate conversation_ids found"

    def test_branch_names_encode_initiative(self, sessions):
        for s in sessions:
            branch = s.get("branch_name", "")
            initiative = s.get("initiative_key", "")
            if initiative and branch:
                # branch should contain the initiative key somewhere
                assert initiative in branch or initiative.replace("-", "").lower() in branch.lower(), (
                    f"Session {s['id']}: branch {branch!r} doesn't encode initiative {initiative!r}"
                )

    def test_feature_tag_matches_initiative(self, sessions):
        for s in sessions:
            feat_tag = s.get("feature_tag", "")
            initiative = s.get("initiative_key", "")
            if feat_tag and initiative:
                assert feat_tag == initiative, (
                    f"Session {s['id']}: feature_tag {feat_tag!r} must match initiative_key {initiative!r}"
                )

    def test_timestamps_monotonic_within_session(self, sessions):
        for s in sessions:
            offsets = [t["offset_seconds"] for t in s["traces"]]
            for i in range(1, len(offsets)):
                assert offsets[i] >= offsets[i - 1], (
                    f"Session {s['id']}: trace[{i}].offset_seconds ({offsets[i]}) "
                    f"< trace[{i - 1}].offset_seconds ({offsets[i - 1]}) — not monotonic"
                )

    def test_traces_have_required_fields(self, sessions):
        for s in sessions:
            for i, t in enumerate(s["traces"]):
                assert "event_type" in t, f"Session {s['id']} trace[{i}]: missing event_type"
                assert "verdict" in t, f"Session {s['id']} trace[{i}]: missing verdict"
                assert "offset_seconds" in t, f"Session {s['id']} trace[{i}]: missing offset_seconds"

    def test_verdict_values_valid(self, sessions):
        valid = {"allow", "warn", "block"}
        for s in sessions:
            for i, t in enumerate(s["traces"]):
                v = t.get("verdict")
                assert v in valid, f"Session {s['id']} trace[{i}]: invalid verdict {v!r} (must be {valid})"

    def test_critical_sessions_have_violations(self, sessions):
        critical = [s for s in sessions if s["tier"] == "critical"]
        for s in critical:
            non_allow = [t for t in s["traces"] if t.get("verdict") in ("warn", "block")]
            assert len(non_allow) > 0, f"Critical session {s['id']} has no warn/block traces"

    def test_healthy_sessions_mostly_allow(self, sessions):
        healthy = [s for s in sessions if s["tier"] == "healthy"]
        for s in healthy:
            verdicts = [t["verdict"] for t in s["traces"]]
            allow_count = verdicts.count("allow")
            total = len(verdicts)
            # At least 60% allow (healthy sessions may have 1 warn for realism)
            assert allow_count / total >= 0.6, f"Healthy session {s['id']}: only {allow_count}/{total} allow verdicts"

    def test_blocked_sessions_have_reason(self, sessions):
        for s in sessions:
            for i, t in enumerate(s["traces"]):
                if t.get("verdict") in ("warn", "block"):
                    assert t.get("reason"), f"Session {s['id']} trace[{i}]: verdict={t['verdict']} but no reason"


class TestGovernancePolicies:
    def test_loads_without_error(self):
        policies = loaders.load_governance_policies()
        assert len(policies) >= 4

    def test_required_fields(self):
        policies = loaders.load_governance_policies()
        for p in policies:
            assert "id" in p
            assert "name" in p
            assert "mode" in p
            assert "rules" in p

    def test_modes_valid(self):
        policies = loaders.load_governance_policies()
        for p in policies:
            assert p["mode"] in ("monitor", "enforce"), f"Policy {p['id']}: invalid mode {p['mode']!r}"

    def test_at_least_one_enforce_policy(self):
        policies = loaders.load_governance_policies()
        enforce_policies = [p for p in policies if p["mode"] == "enforce"]
        assert len(enforce_policies) >= 1, "At least one ENFORCE policy must exist"

    def test_rules_are_lists(self):
        policies = loaders.load_governance_policies()
        for p in policies:
            assert isinstance(p["rules"], list), f"Policy {p['id']}: rules must be a list"
            assert len(p["rules"]) > 0, f"Policy {p['id']}: rules must not be empty"


class TestViolations:
    @pytest.fixture(scope="class")
    def violations(self):
        return loaders.load_violations()

    @pytest.fixture(scope="class")
    def sessions(self):
        return loaders.load_sessions()

    def test_loads_without_error(self, violations):
        assert len(violations) >= 5

    def test_expected_totals(self, violations):
        """Verify the violation manifest matches actual session trace verdicts."""
        raw = loaders._load_yaml(loaders.SCENARIOS_DIR / "governance" / "violations.yaml")
        totals = raw.get("expected_totals", {})
        if totals:
            actual_violations = [v for v in violations if "expected_verdict" in v]
            assert len(actual_violations) == totals.get("total_violations", len(actual_violations))

    def test_session_ids_reference_valid_sessions(self, violations, sessions):
        session_ids = {s["id"] for s in sessions}
        for v in violations:
            if "session_id" in v:
                assert v["session_id"] in session_ids, f"Violation references unknown session_id: {v['session_id']!r}"

    def test_verdicts_are_warn_or_block(self, violations):
        for v in violations:
            if "expected_verdict" in v:
                assert v["expected_verdict"] in ("warn", "block"), (
                    f"Violation expected_verdict must be warn or block, got {v['expected_verdict']!r}"
                )


class TestCrossLinks:
    """Verify that cross-entity references are consistent."""

    @pytest.fixture(scope="class")
    def all_data(self):
        return loaders.load_all()

    def test_session_developer_ids_resolve(self, all_data):
        dev_ids = {d["id"] for d in all_data["developers"]}
        for s in all_data["sessions"]:
            assert s["developer_id"] in dev_ids, f"Session {s['id']}: unknown developer_id {s['developer_id']!r}"

    def test_session_repo_ids_resolve(self, all_data):
        repo_ids = {r["id"] for r in all_data["repos"]}
        for s in all_data["sessions"]:
            assert s["repo_id"] in repo_ids, f"Session {s['id']}: unknown repo_id {s['repo_id']!r}"

    def test_loan1842_has_healthy_and_critical_sessions(self, all_data):
        """LOAN-1842 must have both healthy and critical sessions (cross-initiative risk)."""
        loan1842_sessions = [s for s in all_data["sessions"] if s.get("initiative_key") == "LOAN-1842"]
        tiers = {s["tier"] for s in loan1842_sessions}
        assert "healthy" in tiers, "LOAN-1842 must have healthy sessions"
        assert "critical" in tiers, "LOAN-1842 must have critical sessions"

    def test_violation_policy_names_reference_policies(self, all_data):
        policy_names = {p["name"] for p in all_data["policies"]}
        violations = all_data["violations"]
        for v in violations:
            if "policy_name" in v:
                assert v["policy_name"] in policy_names, f"Violation policy_name {v['policy_name']!r} not in policies"


# ── Builder unit tests (no DB) ────────────────────────────────────────────────


class TestBuilders:
    def test_det_uuid_is_deterministic(self):
        a = det_uuid("test-seed-123")
        b = det_uuid("test-seed-123")
        assert a == b

    def test_det_uuid_different_seeds(self):
        a = det_uuid("seed-a")
        b = det_uuid("seed-b")
        assert a != b

    def test_det_uuid_is_valid_uuid(self):
        import uuid

        result = det_uuid("test")
        parsed = uuid.UUID(result)  # raises ValueError if invalid
        assert str(parsed) == result

    def test_compute_cost_sonnet(self):
        cost = compute_cost("claude-sonnet-4-5", input_tokens=1000, output_tokens=500)
        # input: 1000 * 3.0 / 1_000_000 = 0.003
        # output: 500 * 15.0 / 1_000_000 = 0.0075
        expected = round((1000 * 3.0 + 500 * 15.0) / 1_000_000, 6)
        assert abs(cost - expected) < 1e-9

    def test_compute_cost_opus_more_expensive_than_haiku(self):
        haiku_cost = compute_cost("claude-haiku-3-5", 1000, 500)
        opus_cost = compute_cost("claude-opus-4-5", 1000, 500)
        assert opus_cost > haiku_cost * 5, "Opus should be significantly more expensive than Haiku"

    def test_compute_cost_zero_tokens(self):
        cost = compute_cost("claude-sonnet-4-5", 0, 0)
        assert cost == 0.0

    def test_model_rates_all_valid(self):
        for model_id, (inp, out) in MODEL_RATES.items():
            assert inp > 0, f"Model {model_id}: input rate must be positive"
            assert out > 0, f"Model {model_id}: output rate must be positive"
            assert out >= inp, f"Model {model_id}: output rate should be >= input rate"


# ── Integration test (requires live DB) ──────────────────────────────────────


@pytest.mark.integration
class TestIntegrationSeedAndReset:
    """Full round-trip test: seed → verify → reset.

    Requires DATABASE_URL to be set and the schema to be migrated.
    Run with: pytest tests/demo_seed/ -m integration
    """

    def test_ping_database(self):
        from demo_seed.lib.db import ping

        assert ping(), "Cannot connect to database — is DATABASE_URL set?"

    def test_seed_org_dry_run(self):
        """Dry run should not raise and should return non-empty stats."""
        from demo_seed.seed_demo import seed

        stats = seed(org_id=99999, days=30, dry_run=True)
        assert stats is not None

    def test_seed_creates_sessions(self, tmp_path):
        """
        Seed into a dedicated test org (99998) and verify rows are created.
        Cleans up after itself.
        """
        from sqlalchemy import text

        from demo_seed.lib.db import get_session as _get_db
        from demo_seed.seed_demo import _reset_demo_data, seed

        test_org_id = 99998

        # Skip if org doesn't exist (avoid FK violation)
        db = _get_db()
        try:
            org_exists = db.execute(
                text("SELECT 1 FROM organizations WHERE id = :id"),
                {"id": test_org_id},
            ).fetchone()
        finally:
            db.close()

        if not org_exists:
            pytest.skip(f"Org {test_org_id} not in DB — skipping integration insert test")

        # Seed
        stats = seed(org_id=test_org_id, days=7, dry_run=False)

        # Verify
        db = _get_db()
        try:
            count = db.execute(
                text("SELECT COUNT(*) FROM agent_traces WHERE org_id = :org"),
                {"org": test_org_id},
            ).scalar()
            assert count > 0, "Expected agent_traces to be seeded"

            sess_count = db.execute(
                text("SELECT COUNT(*) FROM dev_sessions WHERE org_id = :org"),
                {"org": test_org_id},
            ).scalar()
            assert sess_count > 0, "Expected dev_sessions to be seeded"

        finally:
            # Always clean up
            _reset_demo_data(db, test_org_id)
            db.close()
