"""Parser for the internal validated/deduplicated threat-model JSON format.

This wraps the existing format that ``run_autofix.py`` reads today so that
threat-model findings can participate in the unified ingest pipeline alongside
SARIF and OSV results.
"""

from __future__ import annotations

import logging
from typing import Any

from project_analysis.Auto.ingest.errors import ParseError
from project_analysis.Auto.ingest.models import UnifiedFinding, normalize_severity
from project_analysis.Auto.ingest.stable_id import generate_stable_id

logger = logging.getLogger(__name__)


class ThreatModelParser:
    """Parse the internal threat-model JSON format used by the existing engine."""

    def can_parse(self, data: dict[str, Any]) -> bool:
        if "findings" in data and isinstance(data["findings"], list):
            return True
        inner = data.get("validated_deduplicated_threat_model")
        if isinstance(inner, dict) and "findings" in inner:
            return True
        return False

    def parse(
        self,
        data: dict[str, Any],
        *,
        repo: str = "",
        commit_sha: str = "",
    ) -> list[UnifiedFinding]:
        if not self.can_parse(data):
            raise ParseError(
                source="threat_model",
                message="Not a valid threat-model JSON (missing 'findings' array).",
                detail={"keys": list(data.keys())[:10]},
            )

        findings_raw = data.get("findings") or []
        if not findings_raw:
            inner = data.get("validated_deduplicated_threat_model")
            if isinstance(inner, dict):
                findings_raw = inner.get("findings") or []

        findings: list[UnifiedFinding] = []
        for idx, f in enumerate(findings_raw):
            if not isinstance(f, dict):
                continue
            try:
                findings.append(self._parse_finding(f, index=idx, repo=repo, commit_sha=commit_sha))
            except Exception:
                logger.warning("Skipping unparseable threat-model finding index=%d", idx, exc_info=True)
        return findings

    @staticmethod
    def _parse_finding(
        f: dict[str, Any],
        *,
        index: int,
        repo: str,
        commit_sha: str,
    ) -> UnifiedFinding:
        finding_id_raw = str(f.get("id") or f"finding_{index + 1}")
        title = str(f.get("title") or "")
        description = str(f.get("threat_description") or f.get("description") or "")
        raw_severity = str(f.get("severity") or "medium")
        normalized = normalize_severity(raw_severity)

        # Location extraction
        locations = f.get("locations") or []
        file_path = ""
        start_line: int | None = None
        end_line: int | None = None

        if locations and isinstance(locations[0], dict):
            loc = locations[0]
            file_path = str(loc.get("file") or "")
            lines = loc.get("lines")
            if isinstance(lines, dict):
                start_line = _safe_int(lines.get("start"))
                end_line = _safe_int(lines.get("end", lines.get("start")))
            elif isinstance(lines, str):
                parts = lines.split("-")
                start_line = _safe_int(parts[0])
                end_line = _safe_int(parts[-1]) if len(parts) > 1 else start_line

        # Derive repo from location if not provided
        loc_repo = ""
        if locations and isinstance(locations[0], dict):
            loc_repo = str(locations[0].get("repo") or "")
        effective_repo = repo or loc_repo

        stable_id = generate_stable_id(
            source="threat_model",
            rule_id=finding_id_raw,
            file_path=file_path,
            line_start=start_line,
            repo=effective_repo,
            commit_sha=commit_sha,
        )

        # Tags from archetypes/categories
        tags: list[str] = []
        for key in ("archetype", "category", "sub_category"):
            val = f.get(key)
            if isinstance(val, str) and val.strip():
                tags.append(val.strip())

        return UnifiedFinding(
            id=stable_id,
            source="threat_model",
            source_format="threat_model",
            title=title,
            description=description,
            severity=raw_severity,
            normalized_severity=normalized,
            rule_id=finding_id_raw,
            file_path=file_path,
            start_line=start_line,
            end_line=end_line,
            repo=effective_repo,
            commit_sha=commit_sha,
            tags=tuple(tags),
            raw=f,
        )


def _safe_int(val: Any) -> int | None:
    if val is None:
        return None
    try:
        result = int(val)
        return result if result >= 1 else None
    except (TypeError, ValueError):
        return None
