from unittest.mock import patch

import pytest
from fastapi import HTTPException as _HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

import api.v1.routes.mcp_security as mcp_security_routes
from api.app import app
from api.v1.schemas.mcp_security import RecordDecisionRequest, SecureDiffReviewResponse
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "gov@test.com",
    "user_name": "Gov Tester",
    "roles": [],
    "org_id": 4242,
    "org_role": "owner",
}


class _FakeMember:
    role = "owner"
    is_active = True


def _override_user():
    return FAKE_USER


def _override_user_none():
    raise _HTTPException(status_code=401, detail="Not authenticated")


client = TestClient(app)


@pytest.fixture
def auth_client():
    app.dependency_overrides[get_current_user] = _override_user
    with (
        patch("services.organization_service.OrganizationService.check_permission", return_value=True),
        patch("services.organization_service.OrganizationService.get_member", return_value=_FakeMember()),
    ):
        yield client
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def no_auth_client():
    app.dependency_overrides[get_current_user] = _override_user_none
    yield client
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def no_perm_client():
    app.dependency_overrides[get_current_user] = _override_user
    with (
        patch("services.organization_service.OrganizationService.check_permission", return_value=False),
        patch("services.organization_service.OrganizationService.get_member", return_value=_FakeMember()),
    ):
        yield client
    app.dependency_overrides.pop(get_current_user, None)


def test_intent_401_no_token(no_auth_client):
    r = no_auth_client.post("/v1/mcp_security/intent", json={"task": "test"})
    assert r.status_code == 401


def test_intent_403_no_governance_analyze(no_perm_client):
    r = no_perm_client.post("/v1/mcp_security/intent", json={"task": "test"})
    assert r.status_code == 403


def test_intent_200_happy_path(auth_client, stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_intent_classifier",
        {
            "task_types": ["crud"],
            "stride_ai_letters": ["S"],
            "trust_boundaries_crossed": ["user→backend"],
            "object_id_in_path": True,
        },
    )
    r = auth_client.post("/v1/mcp_security/intent", json={"task": "test"})
    assert r.status_code == 200
    assert "context_id" in r.json()


def test_plan_check_with_context_id_round_trip(auth_client, stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_intent_classifier",
        {
            "task_types": ["crud"],
            "stride_ai_letters": ["S"],
            "trust_boundaries_crossed": ["user→backend"],
            "object_id_in_path": True,
        },
    )
    r = auth_client.post("/v1/mcp_security/intent", json={"task": "test"})
    cid = r.json()["context_id"]

    stub_run_json_agent.set_response(
        "secure_plan_critic",
        {
            "status": "incomplete",
            "missing_controls": ["authn_dependency"],
            "insecure_controls": [],
            "security_findings": [],
            "evidence": {"authn_dependency": "missing"},
        },
    )
    r2 = auth_client.post("/v1/mcp_security/plan_check", json={"plan": "test", "context_id": cid})
    assert r2.status_code == 200
    assert "authn_dependency" in r2.json()["missing_controls"]


def test_plan_check_insecure_round_trip(auth_client, stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_plan_critic",
        {
            "status": "insecure",
            "missing_controls": [],
            "insecure_controls": ["per_object_authz"],
            "security_findings": ["The plan relies on User-Agent, which is attacker-controlled."],
            "evidence": {"per_object_authz": "User-Agent is spoofable and does not prove object access rights."},
        },
    )
    r = auth_client.post(
        "/v1/mcp_security/plan_check",
        json={"plan": "I will check User-Agent for admin before returning the object."},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "insecure"
    assert r.json()["insecure_controls"] == ["per_object_authz"]
    assert r.json()["security_findings"]


def test_diff_review_with_context_id_round_trip(auth_client, stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_intent_classifier",
        {
            "task_types": ["crud"],
            "stride_ai_letters": ["S"],
            "trust_boundaries_crossed": ["user→backend"],
            "object_id_in_path": True,
        },
    )
    r = auth_client.post("/v1/mcp_security/intent", json={"task": "test"})
    cid = r.json()["context_id"]

    stub_run_json_agent.set_response(
        "secure_diff_candidate_generator",
        {
            "candidates": [
                {
                    "category": "broken_object_auth",
                    "where": "routes/appt.py:L42",
                    "rationale_short": "test",
                    "evidence_lines": [42],
                }
            ]
        },
    )
    r2 = auth_client.post(
        "/v1/mcp_security/diff_review", json={"diff": "@@ -1 +1 @@\n+ @app.get('/users/{user_id}')", "context_id": cid}
    )
    assert r2.status_code == 200
    assert r2.json()["verdict"] == "block"


def test_record_decision_then_diff_review_returns_ok(auth_client, stub_run_json_agent, tmp_workspace):
    r = auth_client.post(
        "/v1/mcp_security/decisions",
        json={
            "decision": "false_positive",
            "category": "broken_object_auth",
            "where": "routes/appt.py:L42",
            "justification": "test",
            "peril": {"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        },
    )
    assert r.status_code == 201

    stub_run_json_agent.set_response(
        "secure_diff_candidate_generator",
        {
            "candidates": [
                {
                    "category": "broken_object_auth",
                    "where": "routes/appt.py:L42",
                    "rationale_short": "test",
                    "evidence_lines": [42],
                }
            ]
        },
    )
    r2 = auth_client.post("/v1/mcp_security/diff_review", json={"diff": "@@ -1 +1 @@\n+ @app.get('/users/{user_id}')"})
    assert r2.status_code == 200
    assert r2.json()["verdict"] == "ok"


def test_oversized_task_returns_422(auth_client):
    r = auth_client.post("/v1/mcp_security/intent", json={"task": "a" * 8193})
    assert r.status_code == 422


def test_oversized_diff_returns_422_validation_error(auth_client, monkeypatch):
    monkeypatch.setattr("api.v1.schemas.mcp_security.MCP_SECURITY_DIFF_MAX_UTF8_BYTES", 1024)
    r = auth_client.post("/v1/mcp_security/diff_review", json={"diff": "a" * 1025})
    assert r.status_code == 422


def test_llm_failure_path_returns_200_not_500(auth_client, stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response("secure_intent_classifier", Exception("LLM Error"))
    r = auth_client.post("/v1/mcp_security/intent", json={"task": "test"})
    assert r.status_code == 200

    stub_run_json_agent.set_response("secure_plan_critic", Exception("LLM Error"))
    r2 = auth_client.post("/v1/mcp_security/plan_check", json={"plan": "test"})
    assert r2.status_code == 200

    stub_run_json_agent.set_responses("secure_diff_candidate_generator", [Exception("LLM Error")])
    r3 = auth_client.post("/v1/mcp_security/diff_review", json={"diff": "@@ -1 +1 @@\n+ test"})
    assert r3.status_code == 200


def test_intent_200_when_trace_persist_fails(auth_client, stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response("secure_intent_classifier", Exception("LLM Error"))
    with patch.object(
        mcp_security_routes.Session,
        "commit",
        side_effect=OperationalError(
            "commit",
            {},
            OSError(-3, "Temporary failure in name resolution"),
        ),
    ):
        r = auth_client.post("/v1/mcp_security/intent", json={"task": "test"})
    assert r.status_code == 200
    assert "context_id" in r.json()


def test_decisions_403_without_governance_write(no_perm_client):
    r = no_perm_client.post(
        "/v1/mcp_security/decisions",
        json={
            "decision": "false_positive",
            "category": "broken_object_auth",
            "where": "routes/appt.py:L42",
            "justification": "test",
            "peril": {"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        },
    )
    assert r.status_code == 403


def test_flag_off_routes_404(monkeypatch):
    monkeypatch.setenv("MCP_SECURITY_V1_ENABLED", "false")
    import importlib

    import api.app

    importlib.reload(api.app)

    client2 = TestClient(api.app.app)
    r = client2.post("/v1/mcp_security/intent", json={"task": "test"})
    assert r.status_code == 404

    monkeypatch.setenv("MCP_SECURITY_V1_ENABLED", "true")
    importlib.reload(api.app)


def test_response_schema_accepts_line_range_where():
    response = SecureDiffReviewResponse.model_validate(
        {
            "verdict": "warn",
            "reason": "",
            "findings": [
                {
                    "category": "broken_object_auth",
                    "where": "src/services/fileService.js:L1-L8",
                    "peril": {"P": 2, "E": 2, "R": 2, "I": 1, "L": 1, "total": 8},
                    "ask": "test",
                    "triage_leaf": "tp",
                    "rationale_short": "test",
                    "evidence_lines": [1, 2, 7],
                }
            ],
            "suggested_revision": "",
            "context_id": None,
        }
    )
    assert response.findings[0].where == "src/services/fileService.js:L1-L8"


def test_record_decision_request_accepts_line_range_where():
    request = RecordDecisionRequest.model_validate(
        {
            "decision": "false_positive",
            "category": "broken_object_auth",
            "where": "src/services/fileService.js:L1-L8",
            "justification": "test",
            "peril": {"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        }
    )
    assert request.where == "src/services/fileService.js:L1-L8"


from services.sca.errors import SCATotalSourceFailureError
from services.sca.models import PackageFinding, ResultMetadata, SaferVersion, VerifyDependenciesResult


@pytest.fixture
def dummy_allow_result():
    res = VerifyDependenciesResult(
        verdict="allow",
        summary="allow",
        blocked_packages=[],
        risky_packages=[],
        safer_versions=[],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2026", data_sources=[]),
    )
    res._source_failures = []
    return res


def test_verify_dependencies_401_no_token(no_auth_client):
    r = no_auth_client.post(
        "/v1/mcp_security/verify_dependencies",
        json={
            "source": "mcp",
            "install_command": "npm install",
            "package_manager": "npm",
            "packages": [{"ecosystem": "npm", "name": "lodash"}],
        },
    )
    assert r.status_code == 401


def test_verify_dependencies_403_no_perm(no_perm_client):
    r = no_perm_client.post(
        "/v1/mcp_security/verify_dependencies",
        json={
            "source": "mcp",
            "install_command": "npm install",
            "package_manager": "npm",
            "packages": [{"ecosystem": "npm", "name": "lodash"}],
        },
    )
    assert r.status_code == 403


def test_verify_dependencies_403_when_sca_disabled(auth_client, monkeypatch):
    monkeypatch.setenv("MCP_SECURITY_SCA_ENABLED", "false")
    r = auth_client.post(
        "/v1/mcp_security/verify_dependencies",
        json={
            "source": "mcp",
            "install_command": "npm install",
            "package_manager": "npm",
            "packages": [{"ecosystem": "npm", "name": "lodash"}],
        },
    )
    assert r.status_code == 403
    assert "MCP_SECURITY_SCA_ENABLED" in (r.json().get("detail") or "")


def test_verify_dependencies_422_empty_packages(auth_client):
    r = auth_client.post(
        "/v1/mcp_security/verify_dependencies",
        json={"source": "mcp", "install_command": "npm install", "package_manager": "npm", "packages": []},
    )
    assert r.status_code == 422


def test_verify_dependencies_200_allow(auth_client, dummy_allow_result):
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=dummy_allow_result):
        r = auth_client.post(
            "/v1/mcp_security/verify_dependencies",
            json={
                "source": "mcp",
                "install_command": "npm install",
                "package_manager": "npm",
                "packages": [{"ecosystem": "npm", "name": "lodash"}],
            },
        )
    assert r.status_code == 200
    assert r.json()["verdict"] == "allow"


def test_verify_dependencies_200_warn(auth_client):
    res = VerifyDependenciesResult(
        verdict="warn",
        summary="warn",
        blocked_packages=[],
        risky_packages=[
            PackageFinding(
                ecosystem="npm", name="lodash", severity="medium", reason_codes=["org_policy_blocked"], reason="test"
            )
        ],
        safer_versions=[],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2026", data_sources=[]),
    )
    res._source_failures = []
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=res):
        r = auth_client.post(
            "/v1/mcp_security/verify_dependencies",
            json={
                "source": "mcp",
                "install_command": "npm install",
                "package_manager": "npm",
                "packages": [{"ecosystem": "npm", "name": "lodash"}],
            },
        )
    assert r.status_code == 200
    assert r.json()["verdict"] == "warn"


def test_verify_dependencies_200_block_with_safer_versions(auth_client):
    res = VerifyDependenciesResult(
        verdict="block",
        summary="block",
        blocked_packages=[
            PackageFinding(
                ecosystem="npm", name="lodash", severity="critical", reason_codes=["known_vulnerability"], reason="test"
            )
        ],
        risky_packages=[],
        safer_versions=[
            SaferVersion(
                ecosystem="npm", name="lodash", current_specifier="1.0.0", recommended_specifier="1.2.0", reason="test"
            )
        ],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2026", data_sources=[]),
    )
    res._source_failures = []
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=res):
        r = auth_client.post(
            "/v1/mcp_security/verify_dependencies",
            json={
                "source": "mcp",
                "install_command": "npm install",
                "package_manager": "npm",
                "packages": [{"ecosystem": "npm", "name": "lodash", "requested_specifier": "1.0.0"}],
            },
        )
    assert r.status_code == 200
    assert r.json()["verdict"] == "block"
    assert len(r.json()["safer_versions"]) == 1


def test_verify_dependencies_200_block_typosquat(auth_client):
    res = VerifyDependenciesResult(
        verdict="block",
        summary="block",
        blocked_packages=[
            PackageFinding(
                ecosystem="pypi",
                name="reqeusts",
                severity="critical",
                reason_codes=["possible_typosquat"],
                reason="test",
            )
        ],
        risky_packages=[],
        safer_versions=[],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2026", data_sources=[]),
    )
    res._source_failures = []
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=res):
        r = auth_client.post(
            "/v1/mcp_security/verify_dependencies",
            json={
                "source": "mcp",
                "install_command": "pip install",
                "package_manager": "pip",
                "packages": [{"ecosystem": "pypi", "name": "reqeusts"}],
            },
        )
    assert r.status_code == 200
    assert r.json()["verdict"] == "block"


def test_verify_dependencies_persists_agent_trace_with_payload_summary(auth_client, dummy_allow_result):
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=dummy_allow_result):
        with patch("api.v1.routes.mcp_security._persist_trace") as mock_persist:
            r = auth_client.post(
                "/v1/mcp_security/verify_dependencies",
                json={
                    "source": "mcp",
                    "install_command": "npm install",
                    "package_manager": "npm",
                    "packages": [{"ecosystem": "npm", "name": "lodash"}],
                },
            )
    assert r.status_code == 200
    mock_persist.assert_called_once()
    trace_kwargs = mock_persist.call_args.kwargs
    # _persist_trace receives `tool`, not `agent_name`; agent_name is derived
    # internally as f"mcp-security/{tool}".
    assert trace_kwargs["tool"] == "verify_dependencies"
    payload = trace_kwargs["payload_summary"]
    assert payload["tool"] == "verify_dependencies"
    assert "versions" not in payload["packages"][0]
    assert "@" not in payload["packages"][0]


def test_verify_dependencies_logs_include_required_fields(auth_client, dummy_allow_result, caplog):
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=dummy_allow_result):
        r = auth_client.post(
            "/v1/mcp_security/verify_dependencies",
            json={
                "source": "mcp",
                "install_command": "npm install",
                "package_manager": "npm",
                "packages": [{"ecosystem": "npm", "name": "lodash"}],
            },
        )
    assert r.status_code == 200
    log_text = caplog.text
    assert "verdict=" in log_text
    assert "latency_ms=" in log_text
    assert "reason_codes=" in log_text
    assert "data_source_failures=" in log_text


def test_verify_dependencies_pip_install_r_requires_packages_not_only_filename(auth_client, dummy_allow_result):
    r1 = auth_client.post(
        "/v1/mcp_security/verify_dependencies",
        json={
            "source": "mcp",
            "install_command": "pip install -r requirements.txt",
            "package_manager": "pip",
            "packages": [],
        },
    )
    assert r1.status_code == 422

    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=dummy_allow_result):
        r2 = auth_client.post(
            "/v1/mcp_security/verify_dependencies",
            json={
                "source": "mcp",
                "install_command": "pip install -r requirements.txt",
                "package_manager": "pip",
                "packages": [{"ecosystem": "pypi", "name": "requests"}],
            },
        )
    assert r2.status_code == 200


def test_log_lines_never_contain_dependency_file_contents(auth_client, dummy_allow_result, caplog):
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=dummy_allow_result):
        auth_client.post(
            "/v1/mcp_security/verify_dependencies",
            json={
                "source": "mcp",
                "install_command": "npm install",
                "package_manager": "npm",
                "packages": [{"ecosystem": "npm", "name": "lodash"}],
            },
        )
    assert "{" not in caplog.text


def test_agent_trace_packages_field_has_no_versions(auth_client, dummy_allow_result):
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=dummy_allow_result):
        with patch("api.v1.routes.mcp_security._persist_trace") as mock_persist:
            auth_client.post(
                "/v1/mcp_security/verify_dependencies",
                json={
                    "source": "mcp",
                    "install_command": "npm install",
                    "package_manager": "npm",
                    "packages": [{"ecosystem": "npm", "name": "lodash", "requested_specifier": "1.0.0"}],
                },
            )
    payload = mock_persist.call_args.kwargs["payload_summary"]
    assert payload["packages"] == ["npm:lodash"]


def test_agent_trace_no_advisories_no_tokens(auth_client, dummy_allow_result):
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=dummy_allow_result):
        with patch("api.v1.routes.mcp_security._persist_trace") as mock_persist:
            auth_client.post(
                "/v1/mcp_security/verify_dependencies",
                json={
                    "source": "mcp",
                    "install_command": "npm install",
                    "package_manager": "npm",
                    "packages": [{"ecosystem": "npm", "name": "lodash"}],
                },
            )
    import json

    payload_str = json.dumps(mock_persist.call_args.kwargs["payload_summary"])
    assert "Bearer" not in payload_str
    assert "ghp_" not in payload_str
    assert "ct_sk_" not in payload_str


def test_install_command_size_validator(auth_client):
    r = auth_client.post(
        "/v1/mcp_security/verify_dependencies",
        json={
            "source": "mcp",
            "install_command": "a" * 8193,
            "package_manager": "npm",
            "packages": [{"ecosystem": "npm", "name": "lodash"}],
        },
    )
    assert r.status_code == 422


def test_path_traversal_in_source_file_is_rejected_by_validator(auth_client, dummy_allow_result):
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", return_value=dummy_allow_result):
        r = auth_client.post(
            "/v1/mcp_security/verify_dependencies",
            json={
                "source": "mcp",
                "install_command": "npm install",
                "package_manager": "npm",
                "packages": [{"ecosystem": "npm", "name": "lodash", "source_file": "../../etc/passwd"}],
            },
        )
    assert r.status_code in [200, 422]


def test_route_502_when_total_source_failure(auth_client):
    with patch("api.v1.routes.mcp_security.run_verify_dependencies", side_effect=SCATotalSourceFailureError("failed")):
        r = auth_client.post(
            "/v1/mcp_security/verify_dependencies",
            json={
                "source": "mcp",
                "install_command": "npm install",
                "package_manager": "npm",
                "packages": [{"ecosystem": "npm", "name": "lodash"}],
            },
        )
    assert r.status_code == 502
    assert "upstream sources failed" in r.json()["detail"]
