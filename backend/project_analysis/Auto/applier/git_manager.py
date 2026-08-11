from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GitActionResult:
    success: bool
    error: str | None = None
    output: str = ""


class GitManager:
    def __init__(self, repo_root: str | Path) -> None:
        self.repo_root = Path(repo_root)

    def create_branch(self, branch_name: str) -> GitActionResult:
        exists = self._run(["git", "branch", "--list", branch_name])
        if not exists.success:
            return exists
        if exists.output.strip():
            return self._run(["git", "checkout", branch_name])
        return self._run(["git", "checkout", "-b", branch_name])

    def stage_changes(self, file_path: str | Path) -> GitActionResult:
        return self._run(["git", "add", str(file_path)])

    def commit(self, message: str) -> GitActionResult:
        return self._run(["git", "commit", "-m", message])

    def push(self, branch_name: str) -> GitActionResult:
        return self._run(["git", "push", "-u", "origin", branch_name])

    def revert_file(self, file_path: str | Path) -> GitActionResult:
        return self._run(["git", "checkout", "--", str(file_path)])

    def is_clean(self) -> GitActionResult:
        result = self._run(["git", "status", "--porcelain"])
        if not result.success:
            return result
        if result.output.strip():
            return GitActionResult(success=False, error="repo_not_clean", output=result.output)
        return GitActionResult(success=True, output=result.output)

    def _run(self, cmd: list[str]) -> GitActionResult:
        try:
            completed = subprocess.run(
                cmd,
                cwd=self.repo_root,
                text=True,
                capture_output=True,
                check=False,
            )
            output = (completed.stdout or "") + (completed.stderr or "")
            if completed.returncode != 0:
                return GitActionResult(success=False, error=f"command_failed:{' '.join(cmd)}", output=output)
            return GitActionResult(success=True, output=output)
        except Exception as exc:
            return GitActionResult(success=False, error=str(exc))
