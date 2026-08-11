from __future__ import annotations

from pathlib import Path

from project_analysis.Auto.applier.apply_patch import apply_patch


def test_apply_patch_success_single_file(tmp_path: Path) -> None:
    target = tmp_path / "app.py"
    target.write_text("x = 1\n", encoding="utf-8")
    diff = "\n".join(
        [
            "--- a/app.py",
            "+++ b/app.py",
            "@@ -1 +1 @@",
            "-x = 1",
            "+x = 2",
        ]
    )
    result = apply_patch(target, diff)
    assert result.success is True
    assert target.read_text(encoding="utf-8") == "x = 2\n"


def test_apply_patch_narrows_multi_file_diff_to_primary(tmp_path: Path) -> None:
    """apply_patch narrows a multi-file diff to the primary file's section only."""
    target = tmp_path / "app.py"
    target.write_text("x = 1\n", encoding="utf-8")
    diff = "\n".join(
        [
            "--- a/app.py",
            "+++ b/app.py",
            "@@ -1 +1 @@",
            "-x = 1",
            "+x = 2",
            "--- a/other.py",
            "+++ b/other.py",
            "@@ -1 +1 @@",
            "-a = 1",
            "+a = 2",
        ]
    )
    result = apply_patch(target, diff)
    # Should succeed: narrows to app.py section.
    assert result.success is True, f"Expected narrowed apply to succeed: {result.error}"
    assert result.modified_content == "x = 2\n"


def test_apply_patch_accepts_repo_relative_diff_on_temp_path(tmp_path: Path) -> None:
    """VFS temp files (basename only) should accept diffs targeting the inner repo path."""
    target = tmp_path / "vulnerable_lab.py"
    target.write_text("SECRET = 'bad'\n", encoding="utf-8")
    diff = "\n".join(
        [
            "--- a/synthetic_tier_lab/vulnerable_lab.py",
            "+++ b/synthetic_tier_lab/vulnerable_lab.py",
            "@@ -1 +1 @@",
            "-SECRET = 'bad'",
            "+SECRET = os.getenv('SECRET')",
        ]
    )
    result = apply_patch(
        target,
        diff,
        file_content="SECRET = 'bad'\n",
        repo_relative_path="synthetic_tier_lab/vulnerable_lab.py",
    )
    assert result.success is True
    assert "os.getenv" in result.modified_content


def test_engine_apply_diff_returns_none_on_bad_diff() -> None:
    from project_analysis.Auto.engine import AutoFixEngine

    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
    original = "x = 1\n"
    bad_diff = "\n".join(
        [
            "--- a/app.py",
            "+++ b/app.py",
            "@@ -99 +99 @@",
            "-x = 1",
            "+x = 2",
        ]
    )
    assert engine._apply_diff_to_content(original, bad_diff) is None
    assert engine._apply_diff_to_content(original, "") == original


def test_engine_canonicalize_patch_produces_applicable_diff(tmp_path: Path) -> None:
    from project_analysis.Auto.engine import AutoFixEngine

    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
    source_file = Path("1/repos/o/r/codebase/synthetic_tier_lab/vulnerable_lab.py")
    original = "SECRET = 'bad'\n"
    modified = "SECRET = os.getenv('SECRET')\n"
    bad_llm_diff = "\n".join(
        [
            "--- a/wrong/path.py",
            "+++ b/wrong/path.py",
            "@@ -99 +99 @@",
            "-SECRET = 'bad'",
            "+SECRET = os.getenv('SECRET')",
        ]
    )
    canonical = engine._canonicalize_patch_for_apply(
        original,
        modified,
        bad_llm_diff,
        source_file,
    )
    result = apply_patch(
        tmp_path / "vulnerable_lab.py",
        canonical,
        file_content=original,
        repo_relative_path="synthetic_tier_lab/vulnerable_lab.py",
    )
    assert result.success is True
    assert "os.getenv" in result.modified_content


def test_engine_apply_patch_with_fallbacks_direct_content(tmp_path: Path) -> None:
    from project_analysis.Auto.codemods.base import PatchResult
    from project_analysis.Auto.engine import AutoFixEngine

    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
    target = tmp_path / "vulnerable_lab.py"
    original = "SECRET = 'bad'\n"
    modified = "SECRET = os.getenv('SECRET')\n"
    bad_diff = "\n".join(
        [
            "--- a/synthetic_tier_lab/vulnerable_lab.py",
            "+++ b/synthetic_tier_lab/vulnerable_lab.py",
            "@@ -99 +99 @@",
            "-SECRET = 'bad'",
            "+SECRET = os.getenv('SECRET')",
        ]
    )
    patch_result = PatchResult(
        original_code=original,
        modified_code=modified,
        diff=bad_diff,
        success=True,
    )
    apply_result = engine._apply_patch_with_fallbacks(
        target,
        patch_result,
        "synthetic_tier_lab/vulnerable_lab.py",
        source_file=Path("1/repos/o/r/codebase/synthetic_tier_lab/vulnerable_lab.py"),
        write_to_disk=True,
    )
    assert apply_result.success is True
    assert apply_result.metadata.get("apply_strategy") in {"canonical_diff", "direct_content_write"}
    assert target.read_text(encoding="utf-8") == modified
