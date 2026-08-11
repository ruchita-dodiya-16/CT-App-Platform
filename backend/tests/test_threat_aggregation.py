"""Tests for deterministic threat finding aggregation."""

from __future__ import annotations

import json

from project_analysis.threat_aggregation import (
    aggregate_sub_agent_findings,
    augment_threat_model_from_sub_results,
    extract_findings_from_text,
    merge_threat_model_findings,
)


def test_extract_findings_from_threat_candidate_json() -> None:
    payload = {
        "schema_version": "threat_candidate.v1",
        "findings": [
            {
                "title": "Webhook bypass",
                "severity_raw": "critical",
                "category": "auth",
                "file_path": "src/modules/integrations/webhooks.ts",
                "line": 9,
                "evidence": ["if (!secret) return false;"],
            }
        ],
    }
    text = json.dumps(payload)
    findings = extract_findings_from_text(text, agent_key="untrusted_input_flow")
    assert len(findings) == 1
    assert findings[0]["severity"] == "critical"
    assert findings[0]["source_agent"] == "untrusted_input_flow"


def test_extract_findings_from_markdown_fenced_json() -> None:
    text = """## Summary
Done.

```json
{
  "schema_version": "threat_candidate.v1",
  "findings": [
    {
      "title": "IDOR on orders",
      "severity": "high",
      "file_path": "src/modules/orders/routes.ts",
      "line": 15
    }
  ]
}
```
"""
    findings = extract_findings_from_text(text, agent_key="authorization_invariant")
    assert len(findings) == 1
    assert findings[0]["title"] == "IDOR on orders"


def test_aggregate_sub_agent_findings_deduplicates_by_title() -> None:
    sub_results = {
        "untrusted_input_flow": json.dumps(
            {
                "schema_version": "threat_candidate.v1",
                "findings": [
                    {
                        "title": "Webhook bypass",
                        "severity": "medium",
                        "file_path": "a.ts",
                        "line": 1,
                    }
                ],
            }
        ),
        "integrity_boundary": json.dumps(
            {
                "schema_version": "threat_candidate.v1",
                "findings": [
                    {
                        "title": "Webhook bypass",
                        "severity": "critical",
                        "file_path": "a.ts",
                        "line": 1,
                    }
                ],
            }
        ),
    }
    merged = aggregate_sub_agent_findings(sub_results)
    assert len(merged) == 1
    assert merged[0]["severity"] == "critical"


def test_merge_threat_model_findings_unions_supervisor_and_sub_agents() -> None:
    existing = {
        "metadata": {"generated_at": "2025-01-01T00:00:00Z", "repositories": ["org/repo"]},
        "findings": [
            {
                "title": "Supervisor finding",
                "severity": "medium",
                "file_path": "src/server/index.ts",
                "line": 10,
            }
        ],
    }
    sub_findings = [
        {
            "title": "Sub-agent finding",
            "severity_raw": "high",
            "file_path": "src/core/auth.ts",
            "line": 5,
        }
    ]
    merged = merge_threat_model_findings(existing, sub_findings, ["org/repo"])
    assert len(merged["findings"]) == 2
    assert merged["metadata"]["total_findings"] == 2


def test_augment_threat_model_from_sub_results_writes_file(tmp_path) -> None:
    path = tmp_path / "threat_model.json"
    path.write_text(
        json.dumps(
            {
                "metadata": {"generated_at": "2025-01-01T00:00:00Z", "repositories": ["org/repo"]},
                "findings": [{"title": "A", "severity": "low", "file_path": "a.ts", "line": 1}],
            }
        ),
        encoding="utf-8",
    )
    sub_results = {
        "state_machine": json.dumps(
            {
                "schema_version": "threat_candidate.v1",
                "findings": [
                    {"title": "B", "severity": "high", "file_path": "b.ts", "line": 2},
                    {"title": "C", "severity": "medium", "file_path": "c.ts", "line": 3},
                ],
            }
        )
    }
    updated = augment_threat_model_from_sub_results(path, sub_results, ["org/repo"])
    assert updated is True
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["findings"]) == 3
