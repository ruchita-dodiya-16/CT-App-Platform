"""Tests for robust LLM JSON parsing."""

from __future__ import annotations

import base64
import json

from project_analysis.Auto.llm.json_parse import (
    decode_patch_diff_from_dict,
    extract_json_string_field,
    parse_llm_json_object,
    recover_llm_json_object,
)


def test_parse_plain_json_object():
    data = parse_llm_json_object('{"status":"ok","confidence":0.9}')
    assert data == {"status": "ok", "confidence": 0.9}


def test_parse_markdown_fenced_json():
    raw = """```json
{"schema_version":"autofix.patch_agent.v1","patch_available":true}
```"""
    data = parse_llm_json_object(raw)
    assert data is not None
    assert data["schema_version"] == "autofix.patch_agent.v1"


def test_parse_json_with_leading_prose():
    raw = 'Here is the result:\n{"passed": true, "confidence": 0.8}\nThanks.'
    data = parse_llm_json_object(raw)
    assert data == {"passed": True, "confidence": 0.8}


def test_parse_json_with_unescaped_newlines_in_diff_string():
    raw = """{
  "schema_version": "autofix.patch_agent.v1",
  "unified_diff": "--- a/x.ts
+++ b/x.ts
@@ -1 +1 @@
-old
+new",
  "patch_available": true
}"""
    data = parse_llm_json_object(raw)
    assert data is not None
    assert "old" in data["unified_diff"]
    assert "new" in data["unified_diff"]


def test_extract_unified_diff_from_truncated_json():
    raw = """{
  "schema_version": "autofix.patch_agent.v1",
  "unified_diff": "--- a/x.ts\\n+++ b/x.ts\\n@@ -1 +1 @@\\n-old\\n+new",
  "security_fix_summary": "Replace hardcoded"""
    diff = extract_json_string_field(raw, "unified_diff")
    assert diff is not None
    assert "-old" in diff
    assert "+new" in diff


def test_parse_v1_patch_agent_schema_populates_gateway_shape():
    raw = """{
  "schema_version": "autofix.patch_agent.v1",
  "patch_available": true,
  "unified_diff": "--- a/f.py\\n+++ b/f.py\\n@@ -1 +1 @@\\n-x\\n+y",
  "confidence": 0.88
}"""
    from project_analysis.Auto.llm.gateway import _parse_candidates

    cands = _parse_candidates(raw, model="test", prompt_version="patch_agent")
    assert len(cands) == 1
    assert "-x" in cands[0].patch_unified_diff


def test_patch_agent_parse_response_recovers_from_broken_json():
    from pathlib import Path

    from project_analysis.Auto.llm.contracts import LLMResponse, LLMUsage
    from project_analysis.Auto.llm.patch_agent import PatchAgent

    raw = """{
  "unified_diff": "--- a/x.ts
+++ b/x.ts
@@ -1 +1 @@
-secret='x'
+secret=os.getenv('X')",
  "patch_available": true
}"""
    agent = PatchAgent()
    result = agent._parse_response(
        LLMResponse(
            candidates=[],
            raw_response=raw,
            model="m",
            usage=LLMUsage(),
            finish_reason="stop",
        ),
        source_file=Path("x.ts"),
    )
    assert result.success is True
    assert "secret=" in result.diff


def test_recover_base64_patch_payload():
    diff = "--- a/x.ts\n+++ b/x.ts\n@@ -1 +1 @@\n-old\n+new\n"
    b64 = base64.b64encode(diff.encode()).decode()
    raw = json.dumps({"patch_available": True, "diff_encoding": "base64", "unified_diff_b64": b64})
    result = recover_llm_json_object(raw)
    assert result.data is not None
    decoded, src = decode_patch_diff_from_dict(result.data)
    assert src == "base64"
    assert "+new" in decoded


def test_recover_diff_lines_payload():
    raw = json.dumps(
        {
            "patch_available": True,
            "diff_lines": ["--- a/x.ts", "+++ b/x.ts", "@@ -1 +1 @@", "-old", "+new"],
        }
    )
    result = recover_llm_json_object(raw)
    decoded, src = decode_patch_diff_from_dict(result.data or {})
    assert src == "diff_lines"
    assert "+new" in decoded
