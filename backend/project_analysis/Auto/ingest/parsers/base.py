"""Base protocol for finding parsers."""

from __future__ import annotations

from typing import Any, Protocol

from project_analysis.Auto.ingest.models import UnifiedFinding


class FindingParser(Protocol):
    """Interface that every scanner parser must implement."""

    def can_parse(self, data: dict[str, Any]) -> bool:
        """Return True if *data* looks like a valid payload for this parser."""
        ...

    def parse(
        self,
        data: dict[str, Any],
        *,
        repo: str = "",
        commit_sha: str = "",
    ) -> list[UnifiedFinding]:
        """Parse *data* into a list of unified findings."""
        ...
