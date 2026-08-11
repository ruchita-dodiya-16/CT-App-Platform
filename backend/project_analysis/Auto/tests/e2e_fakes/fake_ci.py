"""Fake CI status provider for AutoFix merge gate tests.

Simulates check-run / combined-status responses without hitting GitHub.
"""

from __future__ import annotations

from typing import Any


class FakeCIProvider:
    """Configurable CI state provider.

    Pass an instance to FakeGitHubClient or use directly in monkeypatch.

    ci_state values:
        "success"  – all checks passed; auto-merge allowed
        "failure"  – checks failed; auto-merge blocked
        "pending"  – checks not yet complete; auto-merge blocked
        "unknown"  – no checks registered; behaviour depends on policy
    """

    def __init__(self, state: str = "success") -> None:
        assert state in ("success", "failure", "pending", "unknown"), f"Bad CI state: {state!r}"
        self.state = state

    def get_combined_status(self, sha: str) -> dict[str, Any]:
        return {
            "state": self.state if self.state != "unknown" else "pending",
            "total_count": 0 if self.state == "unknown" else 1,
        }

    def list_check_runs(self, sha: str) -> list[dict[str, Any]]:
        if self.state == "unknown":
            return []
        conclusion = "success" if self.state == "success" else "failure"
        return [
            {
                "name": "ci/test",
                "status": "completed",
                "conclusion": conclusion,
                "details_url": "",
            }
        ]

    def patch_client(self, client: Any) -> None:
        """Monkey-patch a FakeGitHubClient with this CI state."""
        client._ci_state = self.state
