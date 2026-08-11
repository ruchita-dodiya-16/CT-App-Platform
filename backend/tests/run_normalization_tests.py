"""Standalone runner for finding normalization tests (no conftest/DB needed)."""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

from project_analysis.meta_orchestrator_agent import normalize_verified_findings_key

failures = []


def check(name, cond, detail=""):
    if cond:
        print(f"  PASS  {name}")
    else:
        print(f"  FAIL  {name}" + (f" — {detail}" if detail else ""))
        failures.append(name)


print("=== normalize_verified_findings_key ===")

# Test 1: verified_findings aliased to findings
payload = {
    "schema_version": "verified_threat_model.v1",
    "project_id": 53,
    "verified_findings": [
        {
            "title": "x",
            "severity_label": "low",
            "file_path": "repo/codebase/a.ts",
            "line": 1,
            "remediation": "fix it",
            "description": "desc",
        }
    ],
}
normalize_verified_findings_key(payload)
check("verified_findings aliased to findings", "findings" in payload)
check("same list reference", payload["findings"] is payload["verified_findings"])

# Test 2: locations synthesized from file_path + line
finding = {
    "title": "Webhook tenantId injection",
    "severity_label": "critical",
    "file_path": "jash-CT/m1.1/codebase/src/modules/integrations/routes.ts",
    "line": 19,
    "description": "Webhook handler extracts tenantId",
    "impact": "Cross-tenant data pollution",
    "remediation": "Never trust tenantId.",
    "cwe": "CWE-639",
}
payload = {"verified_findings": [finding]}
normalize_verified_findings_key(payload)
f = payload["findings"][0]
check("locations synthesized", isinstance(f.get("locations"), list) and len(f["locations"]) == 1)
check(
    "locations file",
    f.get("locations", [{}])[0].get("file") == "jash-CT/m1.1/codebase/src/modules/integrations/routes.ts",
)
check("locations lines 19-19", f.get("locations", [{}])[0].get("lines") == "19-19")

# Test 3: fix synthesized from remediation
check("fix synthesized from remediation", f.get("fix") == "Never trust tenantId.")

# Test 4: threat_description synthesized from description
check("threat_description synthesized", f.get("threat_description") == "Webhook handler extracts tenantId")

# Test 5: severity_label → severity
finding2 = {"title": "Y", "severity_label": "high", "file_path": "repo/codebase/b.ts", "line": 5}
payload2 = {"verified_findings": [finding2]}
normalize_verified_findings_key(payload2)
check("severity_label aliased", payload2["findings"][0].get("severity") == "high")

# Test 6: canonical fields NOT overwritten
canonical = {
    "title": "Canon",
    "threat_description": "Original TDesc",
    "severity": "critical",
    "locations": [{"repo": "r", "file": "codebase/w.ts", "lines": "9-12"}],
    "fix": "Original fix",
}
payload3 = {"findings": [canonical]}
normalize_verified_findings_key(payload3)
fc = payload3["findings"][0]
check("canonical locations not overwritten", fc["locations"][0]["file"] == "codebase/w.ts")
check("canonical fix not overwritten", fc["fix"] == "Original fix")
check("canonical threat_description not overwritten", fc["threat_description"] == "Original TDesc")

# Test 7: missing file_path — no crash, no locations
finding3 = {"title": "Minimal", "severity": "low"}
payload4 = {"findings": [finding3]}
normalize_verified_findings_key(payload4)
check("missing file_path no crash", True)
check("missing file_path no locations added", "locations" not in payload4["findings"][0])

# Test 8: missing remediation — no crash, no fix
finding4 = {"title": "No fix", "file_path": "repo/codebase/x.ts", "line": 5, "severity": "low"}
payload5 = {"findings": [finding4]}
normalize_verified_findings_key(payload5)
check("missing remediation no fix added", "fix" not in payload5["findings"][0])

# Test 9: recommendation fallback
finding5 = {"title": "X", "severity": "low", "recommendation": "Patch it"}
payload6 = {"findings": [finding5]}
normalize_verified_findings_key(payload6)
check("recommendation fallback for fix", payload6["findings"][0].get("fix") == "Patch it")

# Test 10: recommended_fix fallback
finding6 = {"title": "X", "severity": "low", "recommended_fix": "Use allowlist"}
payload7 = {"findings": [finding6]}
normalize_verified_findings_key(payload7)
check("recommended_fix fallback for fix", payload7["findings"][0].get("fix") == "Use allowlist")

# Test 11: non-dict entries skipped
payload8 = {"findings": ["not-a-dict", None, 42]}
try:
    normalize_verified_findings_key(payload8)
    check("non-dict entries no crash", True)
except Exception as e:
    check("non-dict entries no crash", False, str(e))

# Test 12: empty findings list
payload9 = {"verified_findings": []}
normalize_verified_findings_key(payload9)
check("empty findings list", payload9["findings"] == [])

# Test 13: regression project 53 full fixture
fixture = {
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
    "evidence": "const tenantId = ...",
    "impact": "Cross-tenant data pollution and potential privilege escalation through event injection",
    "remediation": "Never trust tenantId from webhook payload. Derive tenantId only from authenticated context.",
    "needs_manual_review": False,
    "severity": "critical",
}
payload_reg = {"schema_version": "verified_threat_model.v1", "project_id": 53, "verified_findings": [fixture]}
normalize_verified_findings_key(payload_reg)
fr = payload_reg["findings"][0]
check("regression: description present", bool(fr.get("description")))
check("regression: threat_description synthesized", fr.get("threat_description") == fixture["description"])
check("regression: impact present", bool(fr.get("impact")))
check("regression: cwe present", fr.get("cwe") == "CWE-639")
check("regression: locations synthesized", bool(fr.get("locations")))
check(
    "regression: locations file correct",
    fr.get("locations", [{}])[0].get("file") == "jash-CT/m1.1/codebase/src/modules/integrations/routes.ts",
)
check("regression: locations lines 19-19", fr.get("locations", [{}])[0].get("lines") == "19-19")
check("regression: fix synthesized from remediation", fr.get("fix") == fixture["remediation"])
check("regression: severity critical", fr.get("severity") == "critical")

print()
if failures:
    print(f"FAILED: {len(failures)} test(s): {', '.join(failures)}")
    sys.exit(1)
else:
    print(f"All {13} tests PASSED")
