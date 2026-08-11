from __future__ import annotations

from project_analysis.Auto.fix_engine.engine.fix_engine import DeterministicFixEngine


def test_hardcoded_secret_python_to_env_patch() -> None:
    finding = {
        "title": "Hardcoded JWT Secret Key",
        "archetype": "runtime_exposure_mismatch",
        "severity": "critical",
        "locations": [{"file": "backend/auth.py", "lines": "1-1"}],
        "evidence": 'SECRET_KEY = "hardcoded"',
        "fix": "Move to environment variable",
    }
    code = 'SECRET_KEY = "hardcoded"\n'
    engine = DeterministicFixEngine()
    result = engine.execute(finding_payload=finding, code=code, file_path="backend/auth.py")

    assert result["pattern_id"] == "hardcoded-secret-to-env"
    assert 'os.getenv("SECRET_KEY", "")' in result["patch"]
    assert result["validation"]["syntax"] == "pass"
    assert result["tier"] == "TIER_1"


def test_wildcard_cors_python_patch() -> None:
    finding = {
        "title": "Wildcard CORS",
        "archetype": "network_boundary_misconfig",
        "severity": "high",
        "locations": [{"file": "backend/api.py", "lines": "3-9"}],
        "evidence": 'allow_origins=["*"]',
        "fix": "Restrict origins",
    }
    code = (
        "from fastapi.middleware.cors import CORSMiddleware\n"
        "app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_credentials=True)\n"
    )
    engine = DeterministicFixEngine()
    result = engine.execute(finding_payload=finding, code=code, file_path="backend/api.py")

    assert result["pattern_id"] == "cors-wildcard-to-restricted-origins"
    assert "CORS_ALLOWED_ORIGINS" in result["patch"]
    assert result["validation"]["imports"] == "pass"


def test_missing_auth_javascript_patch() -> None:
    finding = {
        "title": "Missing Auth Check",
        "archetype": "missing_authorization",
        "severity": "high",
        "locations": [{"file": "frontend/routes.js", "lines": "10-10"}],
        "evidence": "Unprotected endpoint",
        "fix": "Insert middleware/dependency",
    }
    code = "app.get('/admin', adminHandler)\n"
    engine = DeterministicFixEngine()
    result = engine.execute(finding_payload=finding, code=code, file_path="frontend/routes.js")

    assert result["pattern_id"] == "missing-auth-check-insert-guard"
    assert "requireAuth" in result["patch"]
    assert result["language"] == "javascript"


def test_insecure_token_storage_pattern() -> None:
    finding = {
        "title": "Insecure Token Storage",
        "archetype": "client_storage_exposure",
        "severity": "high",
        "locations": [{"file": "frontend/auth.ts", "lines": "20-20"}],
        "evidence": "localStorage.setItem('token', token)",
        "fix": "Use httpOnly cookie",
    }
    code = "localStorage.setItem('token', token)\n"
    engine = DeterministicFixEngine()
    result = engine.execute(finding_payload=finding, code=code, file_path="frontend/auth.ts")

    assert result["pattern_id"] == "localstorage-token-to-secure-cookie"
    assert "setSecureCookie" in result["patch"]
    assert result["tier"] == "TIER_3"
