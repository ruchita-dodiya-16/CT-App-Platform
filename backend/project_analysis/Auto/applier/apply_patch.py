from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PatchApplyResult:
    success: bool
    file_path: Path
    original_content: str
    modified_content: str
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class MultiFilePatchResult:
    """Result of applying a multi-file unified diff."""

    success: bool
    files_patched: list[str] = field(default_factory=list)
    files_failed: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    # Map of repo-relative path → modified content (for in-memory / GitHub API paths).
    modified_contents: dict[str, str] = field(default_factory=dict)


# Lockfiles that should never be rewritten unless the finding is dependency-related.
_LOCKFILE_NAMES = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "Pipfile.lock",
        "poetry.lock",
        "Cargo.lock",
        "go.sum",
        "composer.lock",
    }
)


def apply_patch(
    file_path: str | Path,
    diff: str,
    expected_original_sha256: str | None = None,
    *,
    file_content: str | None = None,
    write_to_disk: bool = True,
    repo_relative_path: str | None = None,
) -> PatchApplyResult:
    """Apply unified diff to a single file with strict safety checks.

    When *file_content* is supplied, it is used instead of reading from disk.
    When *write_to_disk* is False, the modified content is returned in-memory
    only (for GitHub API commit paths that do not require a local clone).
    """
    path = Path(file_path)
    if file_content is None:
        if not path.is_file():
            return PatchApplyResult(
                success=False,
                file_path=path,
                original_content="",
                modified_content="",
                error="file_not_found",
            )
        current = path.read_text(encoding="utf-8")
    else:
        current = file_content

    if not diff.strip():
        return PatchApplyResult(
            success=False,
            file_path=path,
            original_content=current,
            modified_content=current,
            error="empty_diff",
        )

    if expected_original_sha256 is not None:
        current_hash = hashlib.sha256(current.encode("utf-8")).hexdigest()
        if current_hash != expected_original_sha256:
            return PatchApplyResult(
                success=False,
                file_path=path,
                original_content=current,
                modified_content=current,
                error="file_changed_unexpectedly",
                metadata={"expected_sha256": expected_original_sha256, "current_sha256": current_hash},
            )

    parsed = _parse_target_files(diff)
    if not parsed["ok"]:
        return PatchApplyResult(
            success=False,
            file_path=path,
            original_content=current,
            modified_content=current,
            error=parsed["error"],
            metadata=parsed.get("metadata", {}),
        )
    target_files = parsed["files"]
    # Multi-file diffs: for single-file calls, verify the diff targets match.
    # For callers that pass a primary file path and a multi-file diff, we apply
    # only the section for that file.  Use apply_multi_file_patch for full multi-
    # file handling.
    diff_target = target_files[0] if len(target_files) == 1 else None
    if len(target_files) > 1:
        # Narrow the diff to the primary file's section only.
        from project_analysis.Auto.diff_utils import split_multi_file_diff

        section_diff: str | None = None
        for section_path, section_text in split_multi_file_diff(diff):
            norm = _normalize_diff_path(section_path)
            if _diff_target_matches_apply_path(norm, path, repo_relative_path=repo_relative_path):
                section_diff = section_text
                diff_target = section_path
                break
        if section_diff is None:
            return PatchApplyResult(
                success=False,
                file_path=path,
                original_content=current,
                modified_content=current,
                error="primary_file_not_in_multi_file_diff",
                metadata={"files": target_files, "primary": path.as_posix()},
            )
        diff = section_diff
    normalized_target = _normalize_diff_path(diff_target)
    if normalized_target and not _diff_target_matches_apply_path(
        normalized_target,
        path,
        repo_relative_path=repo_relative_path,
    ):
        return PatchApplyResult(
            success=False,
            file_path=path,
            original_content=current,
            modified_content=current,
            error="unexpected_target_file",
            metadata={
                "diff_target": normalized_target,
                "expected": path.as_posix(),
                "repo_relative_path": repo_relative_path or "",
            },
        )

    applied = _apply_unified_diff(current, diff)
    if applied is None:
        return PatchApplyResult(
            success=False,
            file_path=path,
            original_content=current,
            modified_content=current,
            error="patch_does_not_match_file",
        )

    if write_to_disk:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(applied, encoding="utf-8")
    return PatchApplyResult(
        success=True,
        file_path=path,
        original_content=current,
        modified_content=applied,
    )


def apply_multi_file_patch(
    diff: str,
    workspace_root: str | Path,
    *,
    file_contents: dict[str, str] | None = None,
    write_to_disk: bool = True,
    allow_dependency_files: bool = False,
) -> MultiFilePatchResult:
    """Apply a multi-file unified diff to a workspace.

    Parameters
    ----------
    diff:
        Full multi-file unified diff.
    workspace_root:
        Root of the workspace / repo checkout.  All paths in the diff must
        resolve to files inside this directory.
    file_contents:
        Optional override: ``{repo_relative_path: content}`` — used when the
        actual file content is already loaded (VFS / in-memory mode).
    write_to_disk:
        When False, modified content is returned in ``modified_contents`` only.
    allow_dependency_files:
        When True, lockfile rewrites are allowed (use for dependency findings).
    """
    from project_analysis.Auto.diff_utils import check_path_traversal, split_multi_file_diff

    ws_root = Path(workspace_root)
    file_contents = file_contents or {}

    if not diff.strip():
        return MultiFilePatchResult(success=False, error="empty_diff")

    # Global path traversal check.
    if not check_path_traversal(diff, str(ws_root)):
        return MultiFilePatchResult(success=False, error="path_traversal_detected")

    sections = split_multi_file_diff(diff)
    if not sections:
        return MultiFilePatchResult(success=False, error="no_parseable_sections")

    files_patched: list[str] = []
    files_failed: list[dict[str, Any]] = []
    modified_contents: dict[str, str] = {}

    for section_path, section_diff in sections:
        norm_path = _normalize_diff_path(section_path)
        if not norm_path:
            continue

        # Reject lockfile rewrites unless explicitly allowed.
        basename = Path(norm_path).name
        if not allow_dependency_files and basename in _LOCKFILE_NAMES:
            files_failed.append(
                {"path": norm_path, "error": f"lockfile_rewrite_rejected:{basename}"}
            )
            continue

        # Reject binary indicators.
        if "Binary files" in section_diff:
            files_failed.append({"path": norm_path, "error": "binary_file_in_diff"})
            continue

        # Resolve full path — must be inside workspace.
        full_path = (ws_root / norm_path).resolve()
        try:
            full_path.relative_to(ws_root.resolve())
        except ValueError:
            files_failed.append({"path": norm_path, "error": "path_escapes_workspace"})
            continue

        # Get current content.
        if norm_path in file_contents:
            current = file_contents[norm_path]
        elif full_path.is_file():
            try:
                current = full_path.read_text(encoding="utf-8")
            except Exception as exc:
                files_failed.append({"path": norm_path, "error": f"read_failed:{exc}"})
                continue
        else:
            current = ""

        applied = _apply_unified_diff(current, section_diff)
        if applied is None:
            files_failed.append({"path": norm_path, "error": "patch_does_not_match_file"})
            continue

        if write_to_disk:
            try:
                full_path.parent.mkdir(parents=True, exist_ok=True)
                full_path.write_text(applied, encoding="utf-8")
            except Exception as exc:
                files_failed.append({"path": norm_path, "error": f"write_failed:{exc}"})
                continue

        files_patched.append(norm_path)
        modified_contents[norm_path] = applied

    if not files_patched:
        error = "no_sections_applied"
        if files_failed:
            error = files_failed[0]["error"]
        return MultiFilePatchResult(
            success=False,
            files_failed=files_failed,
            error=error,
        )

    return MultiFilePatchResult(
        success=True,
        files_patched=files_patched,
        files_failed=files_failed,
        modified_contents=modified_contents,
    )


def _normalize_diff_path(path_from_diff: str) -> str:
    raw = path_from_diff.strip()
    raw = re.sub(r"^[ab]/", "", raw)
    return raw


def _diff_target_matches_apply_path(
    normalized_target: str,
    apply_path: Path,
    *,
    repo_relative_path: str | None = None,
) -> bool:
    """Return True when a unified-diff target path matches the apply destination.

    VFS mode often materializes sources to a temp file (basename only) while LLM
    diffs reference the repo-relative path — accept basename and inner-path matches.
    """
    expected_posix = apply_path.as_posix()
    if normalized_target in {expected_posix, apply_path.name}:
        return True
    if expected_posix.endswith("/" + normalized_target):
        return True

    repo_rel = (repo_relative_path or "").replace("\\", "/").strip()
    if repo_rel:
        if normalized_target in {repo_rel, Path(repo_rel).name}:
            return True
        if normalized_target.endswith("/" + repo_rel):
            return True
        if Path(normalized_target).name == Path(repo_rel).name:
            return True

    try:
        from project_analysis.Auto.vfs_source_materializer import parse_repo_qualified_path

        parsed = parse_repo_qualified_path(normalized_target)
        if parsed is not None:
            inner = parsed[1]
            if inner == repo_rel or Path(inner).name == apply_path.name:
                return True
            if repo_rel and Path(inner).name == Path(repo_rel).name:
                return True
    except Exception:
        pass

    return Path(normalized_target).name == apply_path.name


def _parse_target_files(diff: str) -> dict[str, Any]:
    files: list[str] = []
    lines = diff.splitlines()
    for idx, line in enumerate(lines):
        if line.startswith("+++ "):
            candidate = line[4:].strip()
            if candidate == "/dev/null":
                return {"ok": False, "error": "file_deletion_not_supported"}
            files.append(candidate)
        if line.startswith("--- ") and idx + 1 >= len(lines):
            return {"ok": False, "error": "malformed_diff"}
    if not files:
        return {"ok": False, "error": "malformed_diff_no_target"}
    return {"ok": True, "files": files}


def _apply_unified_diff(original_code: str, diff_text: str) -> str | None:
    original_lines = original_code.splitlines(keepends=True)
    output: list[str] = []
    src_index = 0
    lines = diff_text.splitlines()
    i = 0
    saw_hunk = False

    while i < len(lines):
        line = lines[i]
        if line.startswith("---") or line.startswith("+++"):
            i += 1
            continue
        if not line.startswith("@@"):
            i += 1
            continue
        saw_hunk = True
        match = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
        if not match:
            return None
        old_start = int(match.group(1)) - 1
        if old_start < src_index:
            return None
        output.extend(original_lines[src_index:old_start])
        src_index = old_start
        i += 1
        while i < len(lines) and not lines[i].startswith("@@"):
            hunk_line = lines[i]
            if hunk_line.startswith("\\"):
                i += 1
                continue
            if not hunk_line:
                prefix = " "
                payload = ""
            else:
                prefix = hunk_line[0]
                payload = hunk_line[1:]

            if prefix == " ":
                if src_index >= len(original_lines):
                    return None
                if original_lines[src_index].rstrip("\n") != payload:
                    return None
                output.append(original_lines[src_index])
                src_index += 1
            elif prefix == "-":
                if src_index >= len(original_lines):
                    return None
                if original_lines[src_index].rstrip("\n") != payload:
                    return None
                src_index += 1
            elif prefix == "+":
                output.append(payload + "\n")
            else:
                return None
            i += 1

    if not saw_hunk:
        return None
    output.extend(original_lines[src_index:])
    return "".join(output)
