from __future__ import annotations

from pathlib import Path

from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.registry import get_pattern_for_finding


def _finding(file_path: str, title: str, archetype: str, categories: list[str], evidence: str, fix: str) -> dict:
    return {
        "title": title,
        "threat_description": "sample",
        "categories": categories,
        "archetype": archetype,
        "severity": "high",
        "confidence": 0.9,
        "locations": [{"repo": "sample", "file": file_path, "lines": "1-1", "role": "api"}],
        "evidence": evidence,
        "attack": {"entry": "api", "path": [], "sink": "handler"},
        "exploit": "sample",
        "impact": "sample",
        "fix": fix,
    }


def test_registry_chooses_js_hardcoded_secret_pattern(tmp_path: Path) -> None:
    source = tmp_path / "auth.js"
    source.write_text('const jwtToken = "hardcoded-client-token";\n', encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Hardcoded Client-Side JWT Token in Frontend Code",
        archetype="integrity_boundary_cross",
        categories=["hardcoded-credentials", "authentication-bypass"],
        evidence='const jwtToken = "hardcoded-client-token"',
        fix="Move to environment variable",
    )
    pattern = get_pattern_for_finding(finding)
    assert pattern is not None
    assert pattern.id == "hardcoded_secret_js"


def test_engine_supports_js_tier1_dry_run_for_hardcoded_secret(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
    source = tmp_path / "auth.js"
    source.write_text('const jwtToken = "hardcoded-client-token";\n', encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Hardcoded Client-Side JWT Token in Frontend Code",
        archetype="integrity_boundary_cross",
        categories=["hardcoded-credentials", "authentication-bypass"],
        evidence='const jwtToken = "hardcoded-client-token"',
        fix="Move to environment variable",
    )

    output = AutoFixEngine(project_id=777, enable_ai_reasoner=False).run({"findings": [finding]})
    first = output["autofix_results"][0]
    assert first["pattern_id"] == "hardcoded_secret_js"
    assert first["tier"] == "TIER_1"
    assert first["strategy"] == "tier1_dry_run_simulated"
    assert "process.env.JWT_TOKEN" in first["patch"]


def test_engine_supports_js_missing_auth_deterministic_patch(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
    source = tmp_path / "routes.js"
    source.write_text(
        'import express from "express";\n\n'
        "const router = express.Router();\n"
        'router.get("/admin/audit", auditHandler);\n',
        encoding="utf-8",
    )
    finding = _finding(
        file_path=str(source),
        title="Missing Authentication Middleware on Admin Audit Endpoint",
        archetype="authorization_invariant_violation",
        categories=["broken-access-control", "information-disclosure"],
        evidence='router.get("/admin/audit", auditHandler)',
        fix="Add auth middleware",
    )
    finding["locations"][0]["lines"] = "4-4"

    output = AutoFixEngine(project_id=888, enable_ai_reasoner=False).run({"findings": [finding]})
    first = output["autofix_results"][0]
    assert first["pattern_id"] == "missing_auth_check_js"
    assert "authMiddleware" in first["patch"]
    assert first["tier"] in {"TIER_1", "TIER_2"}
