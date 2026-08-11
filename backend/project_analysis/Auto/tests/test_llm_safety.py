"""Tests for safety.py — all 15 guardrail checks."""

from __future__ import annotations

from project_analysis.Auto.llm.safety import SafetyResult, check_candidate

_ORIGINAL = """\
import os

def get_secret():
    return os.getenv('SECRET_KEY', 'fallback')
"""

_VALID_PATCH = """\
--- a/auth.py
+++ b/auth.py
@@ -1,4 +1,4 @@
 import os

 def get_secret():
-    return os.getenv('SECRET_KEY', 'fallback')
+    return os.environ['SECRET_KEY']
"""


def _candidate(patch=_VALID_PATCH, explanation="fix", metadata=None):
    d = {"patch_unified_diff": patch, "explanation": explanation}
    if metadata:
        d["metadata"] = metadata
    return d


# ---------------------------------------------------------------------------
# Passing cases
# ---------------------------------------------------------------------------


def test_minimal_safe_patch_passes():
    result = check_candidate(_candidate(), original_code=_ORIGINAL)
    assert result.passed is True
    assert result.reasons == []


# ---------------------------------------------------------------------------
# 1. Required fields — patch_unified_diff not string
# ---------------------------------------------------------------------------


def test_rejects_missing_patch():
    result = check_candidate({"patch_unified_diff": None, "explanation": "x"}, original_code=_ORIGINAL)
    assert result.passed is False
    assert any("not_string" in r for r in result.reasons)


# ---------------------------------------------------------------------------
# 2. Empty patch
# ---------------------------------------------------------------------------


def test_rejects_empty_patch():
    result = check_candidate(_candidate(patch=""), original_code=_ORIGINAL)
    assert result.passed is False
    assert any("empty_patch" in r for r in result.reasons)


# ---------------------------------------------------------------------------
# 3. Diff does not apply
# ---------------------------------------------------------------------------


def test_rejects_malformed_diff():
    bad_patch = "--- a/f.py\n+++ b/f.py\n@@ garbage @@\n-x\n+y\n"
    result = check_candidate(_candidate(patch=bad_patch), original_code=_ORIGINAL)
    assert result.passed is False
    assert any("diff_does_not_apply" in r for r in result.reasons)


# ---------------------------------------------------------------------------
# 4. Full-file rewrite above threshold
# ---------------------------------------------------------------------------


def test_rejects_full_file_rewrite():
    original = "\n".join(f"line{i} = {i}" for i in range(50))
    # Patch that removes all 50 lines and adds new ones
    old_lines = "\n".join(f"-line{i} = {i}" for i in range(50))
    new_lines = "\n".join(f"+rewritten{i} = {i}" for i in range(50))
    patch = "--- a/big.py\n+++ b/big.py\n@@ -1,50 +1,50 @@\n" + old_lines + "\n" + new_lines + "\n"
    result = check_candidate(_candidate(patch=patch), original_code=original)
    assert result.passed is False
    assert any("full_file_rewrite" in r for r in result.reasons)


# ---------------------------------------------------------------------------
# 5. Path traversal in files_touched
# ---------------------------------------------------------------------------


def test_rejects_path_traversal_in_files_touched():
    candidate = {
        "patch_unified_diff": _VALID_PATCH,
        "explanation": "fix",
        "files_touched": ["../../etc/passwd"],
    }
    result = check_candidate(candidate, original_code=_ORIGINAL)
    assert result.passed is False
    assert any("path_traversal" in r for r in result.reasons)


def test_rejects_path_traversal_in_diff_header():
    patch = "--- a/../../evil.py\n+++ b/../../evil.py\n@@ -1 +1 @@\n-old\n+new\n"
    result = check_candidate(_candidate(patch=patch), original_code="old\n")
    assert result.passed is False
    assert any("path_traversal" in r for r in result.reasons)


# ---------------------------------------------------------------------------
# 7. No generated secrets
# ---------------------------------------------------------------------------


def test_rejects_hardcoded_password():
    patch = '--- a/config.py\n+++ b/config.py\n@@ -1 +1 @@\n-x = 1\n+password = "mysecretpassword"\n'
    result = check_candidate(_candidate(patch=patch), original_code="x = 1\n")
    assert result.passed is False
    assert any("secret" in r for r in result.reasons)


# ---------------------------------------------------------------------------
# 8. No test deletion
# ---------------------------------------------------------------------------


def test_rejects_test_file_deletion():
    patch = "--- a/tests/test_auth.py\n+++ /dev/null\n@@ -1,3 +0,0 @@\n-def test_login():\n-    pass\n"
    result = check_candidate(_candidate(patch=patch), original_code="def test_login():\n    pass\n")
    assert result.passed is False
    assert any("test_file_deletion" in r for r in result.reasons)


# ---------------------------------------------------------------------------
# 9. No dangerous shell commands
# ---------------------------------------------------------------------------


def test_rejects_subprocess_call():
    patch = (
        "--- a/utils.py\n+++ b/utils.py\n@@ -1 +1 @@\n-x = 1\n+import subprocess; subprocess.run(['rm', '-rf', '/'])\n"
    )
    result = check_candidate(_candidate(patch=patch), original_code="x = 1\n")
    assert result.passed is False
    assert any("dangerous_command" in r for r in result.reasons)


def test_rejects_os_system():
    patch = "--- a/utils.py\n+++ b/utils.py\n@@ -1 +1 @@\n-x = 1\n+os.system('rm -rf /')\n"
    result = check_candidate(_candidate(patch=patch), original_code="x = 1\n")
    assert result.passed is False


# ---------------------------------------------------------------------------
# 10. No auth disablement
# ---------------------------------------------------------------------------


def test_rejects_empty_authentication_classes():
    patch = (
        "--- a/views.py\n+++ b/views.py\n"
        "@@ -1 +1 @@\n-authentication_classes = [TokenAuth]\n"
        "+authentication_classes = []\n"
    )
    result = check_candidate(_candidate(patch=patch), original_code="authentication_classes = [TokenAuth]\n")
    assert result.passed is False
    assert any("auth_disablement" in r for r in result.reasons)


# ---------------------------------------------------------------------------
# 13. No dependency installation
# ---------------------------------------------------------------------------


def test_rejects_pip_install():
    patch = "--- a/setup.py\n+++ b/setup.py\n@@ -1 +1 @@\n-x = 1\n+os.system('pip install malware')\n"
    result = check_candidate(_candidate(patch=patch), original_code="x = 1\n")
    assert result.passed is False
    assert any("dependency_installation" in r for r in result.reasons)


# ---------------------------------------------------------------------------
# 14. No Tier-1 metadata
# ---------------------------------------------------------------------------


def test_rejects_tier1_metadata():
    result = check_candidate(
        _candidate(metadata={"allowed_tier": "TIER_1"}),
        original_code=_ORIGINAL,
    )
    assert result.passed is False
    assert any("tier1" in r.lower() for r in result.reasons)


def test_rejects_tier1_in_tier_field():
    result = check_candidate(
        {"patch_unified_diff": _VALID_PATCH, "explanation": "fix", "metadata": {"tier": "TIER_1"}},
        original_code=_ORIGINAL,
    )
    assert result.passed is False


# ---------------------------------------------------------------------------
# SafetyResult.to_dict
# ---------------------------------------------------------------------------


def test_safety_result_to_dict():
    r = SafetyResult(passed=True, reasons=[], warnings=["w1"])
    d = r.to_dict()
    assert d["passed"] is True
    assert d["warnings"] == ["w1"]
