"""Tests for the AutoFix codemode learning registry.

Covers:
  1. Tier-1 not reverted → becomes reusable codemode
  2. Tier-2 approved merge → becomes reusable codemode
  3. Reverted Tier-1 → does NOT become codemode
  4. Quarantined codemode not reused
  5. Codemode reuse on future finding
  6. Confidence updates on success/failure
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from project_analysis.Auto.codemods.learned_registry import (
    CodemodeRegistry,
    InMemoryCodemodeStore,
    LearnedCodemode,
    extract_codemode_from_result,
    _DEFAULT_CONFIDENCE,
    _CONFIDENCE_INCREMENT,
    _CONFIDENCE_DECREMENT,
    _QUARANTINE_FLOOR,
)
from project_analysis.Auto.codemods.promotion import (
    promote_tier1_after_stabilization,
    promote_tier2_after_approval,
    quarantine_after_revert,
)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _finding(fid: str = "f-001", threat_type: str = "sql_injection") -> dict[str, Any]:
    return {
        "finding_id": fid,
        "id": fid,
        "title": "SQL Injection",
        "threat_type": threat_type,
        "exploit_type": "classic_sqli",
        "cwe": "CWE-89",
        "control_point": "cursor.execute",
        "severity": "high",
    }


_DIFF = "@@ -1 +1 @@\n-cursor.execute(query)\n+cursor.execute(query, params)\n"


def _make_registry() -> CodemodeRegistry:
    return CodemodeRegistry(store=InMemoryCodemodeStore())


# ── Unit tests ────────────────────────────────────────────────────────────────


def test_extract_codemode_from_result_returns_none_for_empty_diff():
    result = extract_codemode_from_result(
        finding=_finding(),
        patch_diff="",
        language="python",
    )
    assert result is None


def test_extract_codemode_from_result_returns_none_without_threat():
    result = extract_codemode_from_result(
        finding={"finding_id": "f-001"},
        patch_diff=_DIFF,
        language="python",
    )
    assert result is None


def test_extract_codemode_from_result_success():
    cm = extract_codemode_from_result(
        finding=_finding(),
        patch_diff=_DIFF,
        language="python",
        framework="django",
        origin="tier1_automerge",
        pr_number=42,
        merge_sha="abc123",
        run_id="run-001",
    )
    assert cm is not None
    assert cm.threat_type == "sql_injection"
    assert cm.language == "python"
    assert cm.origin == "tier1_automerge"
    assert cm.originating_pr_number == 42


def test_registry_register_and_get():
    reg = _make_registry()
    cm = extract_codemode_from_result(finding=_finding(), patch_diff=_DIFF, language="python")
    registered = reg.register(cm)
    assert registered.id
    retrieved = reg.get_by_id(registered.id)
    assert retrieved is not None
    assert retrieved.threat_type == "sql_injection"


def test_registry_search_by_threat_type():
    reg = _make_registry()
    cm = extract_codemode_from_result(
        finding=_finding(threat_type="sql_injection"), patch_diff=_DIFF, language="python"
    )
    reg.register(cm)
    results = reg.search(threat_type="sql_injection", language="python")
    assert len(results) >= 1
    assert results[0].codemode.threat_type == "sql_injection"


def test_registry_search_no_match():
    reg = _make_registry()
    cm = extract_codemode_from_result(
        finding=_finding(threat_type="xss"), patch_diff=_DIFF, language="python"
    )
    reg.register(cm)
    results = reg.search(threat_type="sqli_unrelated", language="rust")
    assert results == []


def test_promote_increases_confidence():
    reg = _make_registry()
    cm = extract_codemode_from_result(finding=_finding(), patch_diff=_DIFF, language="python")
    reg.register(cm)
    cid = cm.id
    original_conf = reg.get_by_id(cid).confidence
    promoted = reg.promote(cid)
    assert promoted.confidence == pytest.approx(original_conf + _CONFIDENCE_INCREMENT)
    assert promoted.success_count == 1


def test_quarantine_decreases_confidence():
    reg = _make_registry()
    cm = extract_codemode_from_result(finding=_finding(), patch_diff=_DIFF, language="python")
    reg.register(cm)
    cid = cm.id
    original_conf = reg.get_by_id(cid).confidence
    reg.quarantine(cid, reason="test_quarantine")
    updated = reg.get_by_id(cid)
    assert updated.confidence < original_conf
    assert updated.failure_count == 1


def test_quarantined_codemode_not_returned_by_search():
    reg = _make_registry()
    cm = LearnedCodemode(
        threat_type="sql_injection",
        language="python",
        confidence=_QUARANTINE_FLOOR - 0.01,
        status="quarantined",
        patch_template=_DIFF,
    )
    reg._codemodes[cm.id] = cm
    results = reg.search(threat_type="sql_injection", language="python")
    assert all(r.codemode.id != cm.id for r in results)


def test_record_revert_quarantines_on_low_confidence():
    reg = _make_registry()
    cm = LearnedCodemode(
        threat_type="xss",
        language="javascript",
        confidence=_QUARANTINE_FLOOR + 0.01,
        patch_template=_DIFF,
    )
    reg._codemodes[cm.id] = cm
    updated = reg.record_revert(cm.id)
    assert updated.status == "quarantined"
    assert updated.revert_count == 1


def test_all_active_excludes_quarantined():
    reg = _make_registry()
    active_cm = LearnedCodemode(threat_type="sqli", language="python", confidence=0.80, patch_template=_DIFF)
    quarantined_cm = LearnedCodemode(threat_type="sqli", language="python", confidence=0.10, status="quarantined", patch_template=_DIFF)
    reg._codemodes[active_cm.id] = active_cm
    reg._codemodes[quarantined_cm.id] = quarantined_cm
    active = reg.all_active()
    assert active_cm.id in [c.id for c in active]
    assert quarantined_cm.id not in [c.id for c in active]


# ── Promotion pipeline tests ──────────────────────────────────────────────────


def test_promote_tier1_success():
    reg = _make_registry()
    with patch("project_analysis.Auto.codemods.promotion._check_finding_reverted", return_value=False), \
         patch("project_analysis.Auto.codemods.promotion._write_audit_log"):
        result = promote_tier1_after_stabilization(
            finding=_finding(),
            patch_diff=_DIFF,
            language="python",
            pr_number=42,
            merge_sha="abc",
            run_id="run-001",
            registry=reg,
        )
    assert result["promoted"] is True
    assert "codemode_id" in result


def test_promote_tier1_skipped_if_reverted():
    reg = _make_registry()
    with patch("project_analysis.Auto.codemods.promotion._check_finding_reverted", return_value=True):
        result = promote_tier1_after_stabilization(
            finding=_finding(),
            patch_diff=_DIFF,
            language="python",
            registry=reg,
        )
    assert result["promoted"] is False
    assert result["reason"] == "finding_was_reverted"


def test_promote_tier2_success():
    reg = _make_registry()
    with patch("project_analysis.Auto.codemods.promotion._check_finding_reverted", return_value=False), \
         patch("project_analysis.Auto.codemods.promotion._write_audit_log"):
        result = promote_tier2_after_approval(
            finding=_finding(),
            patch_diff=_DIFF,
            language="python",
            pr_number=10,
            merge_sha="def456",
            run_id="run-002",
            registry=reg,
        )
    assert result["promoted"] is True
    cid = result["codemode_id"]
    cm = reg.get_by_id(cid)
    assert cm is not None
    assert cm.origin == "tier2_approved"
    assert cm.confidence == pytest.approx(0.65)


def test_quarantine_after_revert_quarantines_matching():
    reg = _make_registry()
    cm = extract_codemode_from_result(
        finding={**_finding(), "finding_id": "f-revert"},
        patch_diff=_DIFF,
        language="python",
        run_id="run-revert",
    )
    cm.originating_finding_id = "f-revert"
    cm.originating_run_id = "run-revert"
    reg._codemodes[cm.id] = cm

    with patch("project_analysis.Auto.codemods.promotion._write_audit_log"):
        quarantined = quarantine_after_revert(
            finding_id="f-revert", run_id="run-revert", registry=reg
        )
    assert cm.id in quarantined
    updated = reg.get_by_id(cm.id)
    assert updated.revert_count == 1


def test_confidence_capped_at_max():
    reg = _make_registry()
    cm = LearnedCodemode(threat_type="sqli", language="python", confidence=0.98, patch_template=_DIFF)
    reg._codemodes[cm.id] = cm
    for _ in range(10):
        reg.promote(cm.id)
    final = reg.get_by_id(cm.id)
    assert final.confidence <= 0.99
