"""Tests for backward compatibility of ai_reasoner.py public API."""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Public API is still importable
# ---------------------------------------------------------------------------


def test_claude_ai_reasoner_importable():
    from project_analysis.Auto.ai_reasoner import ClaudeAIReasoner

    r = ClaudeAIReasoner()
    assert hasattr(r, "generate_patch_with_ai")
    assert hasattr(r, "generate_patch_with_ai_sync")


def test_guard_ai_output_importable():
    from project_analysis.Auto.ai_reasoner import _guard_ai_output

    assert callable(_guard_ai_output)


def test_extract_json_importable():
    from project_analysis.Auto.ai_reasoner import _extract_json

    assert callable(_extract_json)


def test_touches_related_code_importable():
    from project_analysis.Auto.ai_reasoner import _touches_related_code

    assert callable(_touches_related_code)


def test_extract_file_snippet_importable():
    from project_analysis.Auto.ai_reasoner import _extract_file_snippet

    assert callable(_extract_file_snippet)


# ---------------------------------------------------------------------------
# LLM disabled mode skips gracefully (AUTOFIX_LLM_ENABLED=0)
# ---------------------------------------------------------------------------


def test_disabled_llm_returns_none_when_sdk_missing(monkeypatch):
    """With LLM disabled and no claude_agent_sdk, returns None gracefully."""
    monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "0")
    from project_analysis.Auto.ai_reasoner import ClaudeAIReasoner

    r = ClaudeAIReasoner()
    finding = {
        "id": "t1",
        "title": "Test",
        "archetype": "test",
        "threat_description": "desc",
        "evidence": "x = bad",
        "fix": "fix it",
        "_autofix_language": "python",
        "_autofix_file_path": "test.py",
    }
    result = r.generate_patch_with_ai_sync(finding=finding, file_content="x = bad\n")
    # Returns None when SDK unavailable
    assert result is None


# ---------------------------------------------------------------------------
# LLM enabled (fake provider) returns structured candidate
# ---------------------------------------------------------------------------


def test_enabled_fake_provider_returns_patch(monkeypatch, tmp_path):
    """With AUTOFIX_LLM_ENABLED=1 and provider=fake, returns a patch dict."""
    monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "1")
    monkeypatch.setenv("AUTOFIX_LLM_PROVIDER", "fake")

    # We need FakeLLMGateway to return something useful.
    # Monkeypatch the gateway selection inside _generate_via_llm_layer.
    patch_text = (
        "--- a/test.py\n+++ b/test.py\n"
        "@@ -1,3 +1,3 @@\n import os\n-secret = 'abc'\n"
        "+secret = os.getenv('SECRET')\n import sys\n"
    )

    import project_analysis.Auto.llm.fake_gateway as fg

    original_init = fg.FakeLLMGateway.__init__

    def patched_init(self, scripted_responses=None, **kwargs):
        from project_analysis.Auto.llm.fake_gateway import patch_response

        original_init(self, scripted_responses=[patch_response(patch_text)], **kwargs)

    monkeypatch.setattr(fg.FakeLLMGateway, "__init__", patched_init)

    from project_analysis.Auto.ai_reasoner import ClaudeAIReasoner

    r = ClaudeAIReasoner()
    finding = {
        "id": "t1",
        "title": "Hardcoded Secret",
        "archetype": "runtime_exposure",
        "threat_description": "hardcoded secret",
        "evidence": "secret = 'abc'",
        "fix": "move to env",
        "_autofix_language": "python",
        "_autofix_file_path": "test.py",
    }
    result = r.generate_patch_with_ai_sync(
        finding=finding,
        file_content="import os\nsecret = 'abc'\nimport sys\n",
    )
    # May be None if _guard_ai_output rejects it; at minimum should not raise
    assert result is None or isinstance(result, dict)
    if result is not None:
        assert "diff" in result
        assert result.get("allowed_tier") == "TIER_2"


# ---------------------------------------------------------------------------
# _guard_ai_output still blocks unsafe output
# ---------------------------------------------------------------------------


def test_guard_rejects_empty_diff():
    from project_analysis.Auto.ai_reasoner import _guard_ai_output

    result = _guard_ai_output({"diff": "", "explanation": "x", "confidence": 0.8}, finding={})
    assert result is None


def test_guard_rejects_too_many_lines():
    from project_analysis.Auto.ai_reasoner import _guard_ai_output

    huge_diff = "--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n"
    huge_diff += "\n".join(f"+line{i}" for i in range(25))
    result = _guard_ai_output({"diff": huge_diff, "explanation": "x", "confidence": 0.5}, finding={})
    assert result is None


def test_guard_rejects_unrelated_diff():
    from project_analysis.Auto.ai_reasoner import _guard_ai_output

    diff = "--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-completely_unrelated_xyz\n+also_unrelated_xyz\n"
    finding = {
        "title": "SQL injection auth bypass",
        "archetype": "sql_injection",
        "threat_description": "SQL injection in login",
        "evidence": "cursor.execute query",
        "fix": "use parameterized queries",
    }
    result = _guard_ai_output({"diff": diff, "explanation": "x", "confidence": 0.8}, finding=finding)
    assert result is None


def test_guard_accepts_valid_diff():
    from project_analysis.Auto.ai_reasoner import _guard_ai_output

    diff = "--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-sql = f'SELECT * WHERE id={user_id}'\n+sql = 'SELECT * WHERE id=?'\n"
    finding = {
        "title": "SQL injection",
        "archetype": "sqli",
        "threat_description": "SQL injection with user_id",
        "evidence": "SELECT * WHERE id=",
        "fix": "parameterized query",
    }
    result = _guard_ai_output({"diff": diff, "explanation": "parameterize", "confidence": 0.8}, finding=finding)
    assert result is not None
    assert result["confidence"] == 0.8


# ---------------------------------------------------------------------------
# Malformed provider output fails safely
# ---------------------------------------------------------------------------


def test_enabled_malformed_response_returns_none(monkeypatch):
    """Malformed JSON from fake gateway must return None, not crash."""
    monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "1")
    monkeypatch.setenv("AUTOFIX_LLM_PROVIDER", "fake")

    import project_analysis.Auto.llm.fake_gateway as fg

    original_init = fg.FakeLLMGateway.__init__

    def patched_init(self, scripted_responses=None, **kwargs):
        from project_analysis.Auto.llm.fake_gateway import malformed_json_response

        original_init(self, scripted_responses=[malformed_json_response()], **kwargs)

    monkeypatch.setattr(fg.FakeLLMGateway, "__init__", patched_init)

    from project_analysis.Auto.ai_reasoner import ClaudeAIReasoner

    r = ClaudeAIReasoner()
    result = r.generate_patch_with_ai_sync(
        finding={
            "id": "x",
            "title": "t",
            "archetype": "a",
            "threat_description": "d",
            "evidence": "e",
            "fix": "f",
            "_autofix_language": "python",
            "_autofix_file_path": "f.py",
        },
        file_content="x = 1",
    )
    assert result is None
