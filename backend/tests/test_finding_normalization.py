"""Tests for finding field normalization bridging verified → canonical UI shape.

Covers normalize_verified_findings_key (write/load path) and
normalize_threat_model_for_response (API read path) across four finding shapes:
  1. Flat verifier shape  (file_path/line, remediation, description)
  2. Canonical shape      (locations[], fix, threat_description)
  3. Mixed array          (some flat, some canonical in the same findings list)
  4. Missing optional fields (graceful no-crash)
Plus a regression fixture for the "Tenant ID injection in webhook payloads" finding
from project 53.
"""

from __future__ import annotations

import pytest

from api.v1.normalizers import normalize_threat_model_for_response as _normalize_for_response
from project_analysis.meta_orchestrator_agent import normalize_verified_findings_key

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

FLAT_FINDING = {
    "title": "Webhook payload tenantId injection from untrusted source",
    "category": "authorization",
    "severity_score": 8.5,
    "severity_label": "critical",
    "verified_exploitability": True,
    "file_path": "jash-CT/m1.1/codebase/src/modules/integrations/routes.ts",
    "line": 19,
    "owasp": "A01:2021",
    "cwe": "CWE-639",
    "confidence": 0.95,
    "description": "Webhook handler extracts tenantId from untrusted payload allowing cross-tenant event injection.",
    "evidence": "const tenantId = (payload as { tenantId?: string }).tenantId",
    "impact": "Cross-tenant data pollution and potential privilege escalation through event injection",
    "remediation": "Never trust tenantId from webhook payload. Derive tenantId only from authenticated context.",
    "needs_manual_review": False,
    "severity": "critical",
}

CANONICAL_FINDING = {
    "title": "Webhook signature verification bypass when WEBHOOK_SECRET not configured",
    "threat_description": "Webhook endpoint processes unsigned payloads when WEBHOOK_SECRET is empty.",
    "categories": ["injection", "authentication_bypass"],
    "archetype": "untrusted_input_to_sink",
    "severity": "critical",
    "confidence": 0.9,
    "locations": [
        {
            "repo": "jash-CT/m1.1",
            "file": "codebase/src/modules/integrations/webhooks.ts",
            "lines": "9-12",
            "role": "webhook signature verification",
        }
    ],
    "evidence": ["if (!secret) { return false; }"],
    "attack": {"entry": "POST /api/integrations/webhooks/incoming", "path": [], "sink": "webhook event processing"},
    "exploit": "When WEBHOOK_SECRET is not set the handler accepts any payload.",
    "impact": "Complete bypass of webhook authentication.",
    "fix": "Require WEBHOOK_SECRET at startup.",
    "severity_raw": "critical",
}


def _make_verified_payload(findings):
    return {
        "schema_version": "verified_threat_model.v1",
        "project_id": 53,
        "verified_findings": findings,
    }


def _make_threat_model_payload(findings):
    return {
        "metadata": {"generated_at": "2025-01-17T00:00:00Z", "repositories": [], "total_findings": len(findings)},
        "findings": findings,
    }


# ---------------------------------------------------------------------------
# normalize_verified_findings_key  — write/load path
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestNormalizeVerifiedFindingsKey:
    def test_verified_findings_aliased_to_findings(self):
        payload = _make_verified_payload([dict(FLAT_FINDING)])
        normalize_verified_findings_key(payload)
        assert "findings" in payload
        assert payload["findings"] is payload["verified_findings"]

    def test_flat_shape_synthesizes_locations(self):
        finding = dict(FLAT_FINDING)
        finding.pop("locations", None)
        payload = _make_verified_payload([finding])
        normalize_verified_findings_key(payload)
        f = payload["findings"][0]
        assert f.get("locations") is not None
        assert len(f["locations"]) == 1
        assert f["locations"][0]["file"] == "jash-CT/m1.1/codebase/src/modules/integrations/routes.ts"
        assert f["locations"][0]["lines"] == "19-19"

    def test_flat_shape_synthesizes_fix_from_remediation(self):
        finding = dict(FLAT_FINDING)
        finding.pop("fix", None)
        payload = _make_verified_payload([finding])
        normalize_verified_findings_key(payload)
        f = payload["findings"][0]
        assert f.get("fix") == FLAT_FINDING["remediation"]

    def test_flat_shape_synthesizes_fix_from_recommended_fix(self):
        finding = {**FLAT_FINDING, "recommended_fix": "Use allowlist", "remediation": None}
        finding.pop("fix", None)
        finding.pop("remediation", None)
        payload = _make_verified_payload([finding])
        normalize_verified_findings_key(payload)
        assert payload["findings"][0]["fix"] == "Use allowlist"

    def test_flat_shape_synthesizes_fix_from_recommendation(self):
        finding = {
            "title": "X",
            "severity_label": "low",
            "file_path": "repo/codebase/foo.ts",
            "line": 1,
            "recommendation": "Patch it",
        }
        payload = _make_verified_payload([finding])
        normalize_verified_findings_key(payload)
        assert payload["findings"][0]["fix"] == "Patch it"

    def test_flat_shape_synthesizes_threat_description(self):
        finding = dict(FLAT_FINDING)
        finding.pop("threat_description", None)
        payload = _make_verified_payload([finding])
        normalize_verified_findings_key(payload)
        f = payload["findings"][0]
        assert f["threat_description"] == FLAT_FINDING["description"]

    def test_severity_label_aliased_to_severity(self):
        finding = {**FLAT_FINDING}
        del finding["severity"]
        payload = _make_verified_payload([finding])
        normalize_verified_findings_key(payload)
        assert payload["findings"][0]["severity"] == "critical"

    # --- Canonical shape preservation ---

    def test_canonical_locations_not_overwritten(self):
        finding = dict(CANONICAL_FINDING)
        payload = _make_threat_model_payload([finding])
        normalize_verified_findings_key(payload)
        f = payload["findings"][0]
        assert f["locations"] == CANONICAL_FINDING["locations"], "existing locations must not be replaced"

    def test_canonical_fix_not_overwritten(self):
        finding = dict(CANONICAL_FINDING)
        payload = _make_threat_model_payload([finding])
        normalize_verified_findings_key(payload)
        assert payload["findings"][0]["fix"] == CANONICAL_FINDING["fix"]

    def test_canonical_threat_description_not_overwritten(self):
        finding = {**CANONICAL_FINDING, "description": "different description"}
        payload = _make_threat_model_payload([finding])
        normalize_verified_findings_key(payload)
        assert payload["findings"][0]["threat_description"] == CANONICAL_FINDING["threat_description"]

    # --- Mixed array ---

    def test_mixed_array_normalizes_flat_preserves_canonical(self):
        flat = dict(FLAT_FINDING)
        flat.pop("locations", None)
        flat.pop("fix", None)
        canonical = dict(CANONICAL_FINDING)
        payload = _make_threat_model_payload([flat, canonical])
        payload["verified_findings"] = payload.pop("findings")
        normalize_verified_findings_key(payload)
        findings = payload["findings"]
        # flat finding got synthesized
        assert findings[0].get("locations") is not None
        assert findings[0].get("fix") is not None
        # canonical finding kept its originals
        assert findings[1]["locations"] == CANONICAL_FINDING["locations"]
        assert findings[1]["fix"] == CANONICAL_FINDING["fix"]

    # --- Missing optional fields ---

    def test_missing_file_path_no_crash(self):
        finding = {"title": "Minimal finding", "severity": "low"}
        payload = _make_verified_payload([finding])
        normalize_verified_findings_key(payload)  # must not raise
        assert payload["findings"][0]["title"] == "Minimal finding"
        assert "locations" not in payload["findings"][0]

    def test_missing_remediation_no_crash(self):
        finding = {"title": "No fix", "file_path": "repo/codebase/x.ts", "line": 5, "severity": "low"}
        payload = _make_verified_payload([finding])
        normalize_verified_findings_key(payload)
        assert "fix" not in payload["findings"][0]

    def test_non_dict_finding_skipped(self):
        payload = _make_verified_payload(["not-a-dict", None, 42])
        normalize_verified_findings_key(payload)  # must not raise

    def test_empty_findings_list(self):
        payload = _make_verified_payload([])
        result = normalize_verified_findings_key(payload)
        assert result["findings"] == []

    def test_missing_findings_list(self):
        payload: dict = {"schema_version": "verified_threat_model.v1", "project_id": 1}
        result = normalize_verified_findings_key(payload)
        assert result is payload  # returned unchanged, no crash

    # --- Regression: project 53 fixture ---

    def test_project53_webhook_tenantid_injection(self):
        """Regression: finding from validated_deduplicated_threat_model.json project 53."""
        finding = dict(FLAT_FINDING)
        finding.pop("locations", None)
        finding.pop("fix", None)
        finding.pop("threat_description", None)
        payload = _make_verified_payload([finding])
        normalize_verified_findings_key(payload)
        f = payload["findings"][0]
        # description
        assert f["description"] == FLAT_FINDING["description"]
        # threat_description synthesized
        assert f["threat_description"] == FLAT_FINDING["description"]
        # impact
        assert f["impact"] == FLAT_FINDING["impact"]
        # locations synthesized from file_path + line
        assert f["locations"][0]["file"] == FLAT_FINDING["file_path"]
        assert f["locations"][0]["lines"] == "19-19"
        # fix synthesized from remediation
        assert f["fix"] == FLAT_FINDING["remediation"]
        # cwe preserved
        assert f["cwe"] == "CWE-639"
        # severity
        assert f["severity"] == "critical"


# ---------------------------------------------------------------------------
# _normalize_threat_model_for_response  — API read path
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestNormalizeThreatModelForResponse:
    def test_returns_none_for_none(self):
        assert _normalize_for_response(None) is None

    def test_returns_non_dict_as_is(self):
        assert _normalize_for_response("string") == "string"

    def test_severity_aliased(self):
        payload = _make_threat_model_payload([{**FLAT_FINDING, "severity": None, "severity_label": "high"}])
        del payload["findings"][0]["severity"]
        result = _normalize_for_response(payload)
        assert result["findings"][0]["severity"] == "high"

    def test_locations_synthesized(self):
        finding = {**FLAT_FINDING}
        finding.pop("locations", None)
        finding.pop("fix", None)
        payload = _make_threat_model_payload([finding])
        result = _normalize_for_response(payload)
        f = result["findings"][0]
        assert f["locations"][0]["file"] == FLAT_FINDING["file_path"]
        assert f["locations"][0]["lines"] == "19-19"

    def test_fix_synthesized(self):
        finding = {**FLAT_FINDING}
        finding.pop("fix", None)
        payload = _make_threat_model_payload([finding])
        result = _normalize_for_response(payload)
        assert result["findings"][0]["fix"] == FLAT_FINDING["remediation"]

    def test_original_not_mutated(self):
        finding = {**FLAT_FINDING}
        finding.pop("fix", None)
        finding.pop("locations", None)
        payload = _make_threat_model_payload([finding])
        original_finding = payload["findings"][0]
        _normalize_for_response(payload)
        # original finding dict must not have been mutated
        assert "fix" not in original_finding
        assert "locations" not in original_finding

    def test_canonical_finding_preserved(self):
        payload = _make_threat_model_payload([dict(CANONICAL_FINDING)])
        result = _normalize_for_response(payload)
        f = result["findings"][0]
        assert f["locations"] == CANONICAL_FINDING["locations"]
        assert f["fix"] == CANONICAL_FINDING["fix"]

    def test_regression_project53_all_fields_present(self):
        """Full API response for project 53 webhook finding includes all display fields."""
        finding = dict(FLAT_FINDING)
        finding.pop("locations", None)
        finding.pop("fix", None)
        finding.pop("threat_description", None)
        payload = _make_threat_model_payload([finding])
        result = _normalize_for_response(payload)
        f = result["findings"][0]
        assert f["description"]
        assert f["threat_description"]
        assert f["impact"]
        assert f["cwe"] == "CWE-639"
        assert f["locations"]
        assert f["fix"]
        assert f["severity"] == "critical"
