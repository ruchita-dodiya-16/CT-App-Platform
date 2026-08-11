"""Tests for api/v1/schemas/mcp_security.py — covering validator branches."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from api.v1.schemas.mcp_security import (
    MCP_SECURITY_DIFF_MAX_UTF8_BYTES,
    SECURE_GRAPH_REVIEW_MAX_FILE_BYTES,
    SECURE_GRAPH_REVIEW_MAX_FILES,
    SECURE_GRAPH_REVIEW_MAX_TOTAL_BYTES,
    RecordDecisionRequest,
    SecureDiffReviewRequest,
    SecureGraphReviewFile,
    SecureGraphReviewRequest,
    SecureIntentRequest,
    SecurePlanCheckRequest,
    SecurePlanCheckResponse,
)

# ---------------------------------------------------------------------------
# SecureIntentRequest — task size validator (L30-32)
# ---------------------------------------------------------------------------


def test_intent_request_task_too_large_raises():
    with pytest.raises(ValidationError, match="8KB"):
        SecureIntentRequest(task="a" * (8 * 1024 + 1))


def test_intent_request_task_at_limit_ok():
    req = SecureIntentRequest(task="a" * (8 * 1024))
    assert len(req.task) == 8 * 1024


# ---------------------------------------------------------------------------
# SecureIntentRequest — files_touched validator (L37-40)
# ---------------------------------------------------------------------------


def test_intent_request_file_with_slash_raises():
    with pytest.raises(ValidationError, match="invalid file basename"):
        SecureIntentRequest(task="test", files_touched=["path/to/file.py"])


def test_intent_request_file_with_backslash_raises():
    with pytest.raises(ValidationError, match="invalid file basename"):
        SecureIntentRequest(task="test", files_touched=["path\\file.py"])


def test_intent_request_file_with_dotdot_raises():
    with pytest.raises(ValidationError, match="invalid file basename"):
        SecureIntentRequest(task="test", files_touched=[".."])


def test_intent_request_file_too_long_raises():
    with pytest.raises(ValidationError, match="invalid file basename"):
        SecureIntentRequest(task="test", files_touched=["a" * 257])


def test_intent_request_empty_basename_raises():
    with pytest.raises(ValidationError, match="invalid file basename"):
        SecureIntentRequest(task="test", files_touched=["   "])


def test_intent_request_valid_basenames_ok():
    req = SecureIntentRequest(task="test", files_touched=["auth.py", "models.py"])
    assert len(req.files_touched) == 2


# ---------------------------------------------------------------------------
# SecurePlanCheckRequest — plan size validator (L60-62)
# ---------------------------------------------------------------------------


def test_plan_request_too_large_raises():
    with pytest.raises(ValidationError, match="16KB"):
        SecurePlanCheckRequest(plan="p" * (16 * 1024 + 1))


def test_plan_request_at_limit_ok():
    req = SecurePlanCheckRequest(plan="p" * (16 * 1024))
    assert len(req.plan) == 16 * 1024


def test_plan_response_accepts_insecure_status():
    response = SecurePlanCheckResponse.model_validate(
        {
            "status": "insecure",
            "missing_controls": [],
            "insecure_controls": ["per_object_authz"],
            "security_findings": ["User-Agent is attacker-controlled."],
            "evidence": {"per_object_authz": "User-Agent is spoofable."},
            "suggested_pattern_text": "[per_object_authz]\nserver-side ownership filter",
            "confidence": "high",
            "context_id": None,
        }
    )
    assert response.status == "insecure"
    assert response.insecure_controls == ["per_object_authz"]


# ---------------------------------------------------------------------------
# SecureDiffReviewRequest — diff size validator (L113-115)
# ---------------------------------------------------------------------------


def test_diff_request_too_large_raises():
    oversized = "a" * (MCP_SECURITY_DIFF_MAX_UTF8_BYTES + 1)
    with pytest.raises(ValidationError, match="maximum"):
        SecureDiffReviewRequest(diff=oversized)


def test_diff_request_at_limit_ok():
    req = SecureDiffReviewRequest(diff="a" * MCP_SECURITY_DIFF_MAX_UTF8_BYTES)
    assert len(req.diff) == MCP_SECURITY_DIFF_MAX_UTF8_BYTES


# ---------------------------------------------------------------------------
# SecureGraphReviewFile — path validator (L139-150)
# ---------------------------------------------------------------------------


def test_graph_file_strips_leading_dotslash():
    f = SecureGraphReviewFile(path="./src/a.py")
    assert f.path == "src/a.py"


def test_graph_file_absolute_path_raises():
    with pytest.raises(ValidationError, match="absolute"):
        SecureGraphReviewFile(path="/etc/passwd")


def test_graph_file_parent_traversal_raises():
    with pytest.raises(ValidationError, match="parent"):
        SecureGraphReviewFile(path="src/../etc/passwd")


# ---------------------------------------------------------------------------
# SecureGraphReviewFile — content size validator (L155-159)
# ---------------------------------------------------------------------------


def test_graph_file_content_too_large_raises():
    oversized = "x" * (SECURE_GRAPH_REVIEW_MAX_FILE_BYTES + 1)
    with pytest.raises(ValidationError, match="exceeds"):
        SecureGraphReviewFile(path="src/a.py", content=oversized)


# ---------------------------------------------------------------------------
# SecureGraphReviewRequest — file count validator (L173-177)
# ---------------------------------------------------------------------------


def test_graph_request_too_many_files_raises():
    files = [{"path": f"src/f{i}.py", "content": ""} for i in range(SECURE_GRAPH_REVIEW_MAX_FILES + 1)]
    with pytest.raises(ValidationError, match="too many files"):
        SecureGraphReviewRequest(files=files)


# ---------------------------------------------------------------------------
# SecureGraphReviewRequest — total bytes model validator (L181-189)
# ---------------------------------------------------------------------------


def test_graph_request_total_bytes_exceeded_raises():
    big_content = "x" * (SECURE_GRAPH_REVIEW_MAX_FILE_BYTES - 1)
    files = [{"path": "src/a.py", "content": big_content}, {"path": "src/b.py", "content": big_content}]
    if 2 * len(big_content) > SECURE_GRAPH_REVIEW_MAX_TOTAL_BYTES:
        with pytest.raises(ValidationError, match="total content"):
            SecureGraphReviewRequest(files=files)


# ---------------------------------------------------------------------------
# RecordDecisionRequest — justification size validator (L245)
# ---------------------------------------------------------------------------


def test_decision_justification_too_large_raises():
    with pytest.raises(ValidationError, match="4KB"):
        RecordDecisionRequest(
            decision="false_positive",
            category="broken_object_auth",
            where="src/a.py:L1",
            justification="j" * (4 * 1024 + 1),
            peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        )


def test_decision_justification_at_limit_ok():
    req = RecordDecisionRequest(
        decision="false_positive",
        category="broken_object_auth",
        where="src/a.py:L1",
        justification="j" * (4 * 1024),
        peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
    )
    assert len(req.justification) == 4 * 1024
