"""SARIF v2.1.0 parser — handles Semgrep, CodeQL, Trivy, and Grype output."""

from __future__ import annotations

import logging
from typing import Any

from project_analysis.Auto.ingest.errors import ParseError
from project_analysis.Auto.ingest.models import UnifiedFinding, normalize_severity
from project_analysis.Auto.ingest.stable_id import generate_stable_id

logger = logging.getLogger(__name__)

_SARIF_VERSION_PREFIX = "2.1"

# Map SARIF tool driver names to canonical source labels.
_TOOL_SOURCE_MAP: dict[str, str] = {
    "semgrep": "semgrep",
    "codeql": "codeql",
    "trivy": "trivy",
    "grype": "grype",
}


def _detect_source(tool_name: str) -> str:
    lower = tool_name.lower()
    for key, label in _TOOL_SOURCE_MAP.items():
        if key in lower:
            return label
    return lower or "sarif_unknown"


def _extract_rule_map(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Build rule-id -> rule-descriptor map from run.tool.driver.rules."""
    rules: list[dict[str, Any]] = run.get("tool", {}).get("driver", {}).get("rules") or []
    return {str(r.get("id", "")): r for r in rules if r.get("id")}


def _text_from_message(msg: Any) -> str:
    if isinstance(msg, dict):
        return str(msg.get("text") or msg.get("markdown") or "")
    return str(msg) if msg else ""


def _severity_from_result(result: dict[str, Any], rule: dict[str, Any] | None) -> str:
    # Prefer numeric security-severity from rule properties (more precise)
    if rule:
        props = rule.get("properties") or {}
        for key in ("security-severity", "precision", "problem.severity"):
            val = props.get(key)
            if isinstance(val, str) and val.strip():
                try:
                    score = float(val)
                    if score >= 9.0:
                        return "critical"
                    if score >= 7.0:
                        return "high"
                    if score >= 4.0:
                        return "medium"
                    return "low"
                except ValueError:
                    return val.strip().lower()
        default_level = rule.get("defaultConfiguration", {}).get("level")
        if default_level:
            return str(default_level).lower()

    level = str(result.get("level") or "").lower()
    if level in ("error", "warning", "note", "none"):
        return level
    return "info"


class SarifParser:
    """Parse SARIF v2.1 output from any supported scanner."""

    def can_parse(self, data: dict[str, Any]) -> bool:
        version = str(data.get("version") or "")
        return version.startswith(_SARIF_VERSION_PREFIX) and "runs" in data

    def parse(
        self,
        data: dict[str, Any],
        *,
        repo: str = "",
        commit_sha: str = "",
        source_hint: str = "",
    ) -> list[UnifiedFinding]:
        if not self.can_parse(data):
            raise ParseError(
                source=source_hint or "sarif",
                message="Not a valid SARIF v2.1 document (missing version or runs).",
                detail={"version": data.get("version")},
            )

        runs = data.get("runs") or []
        if not isinstance(runs, list):
            raise ParseError(
                source=source_hint or "sarif",
                message="SARIF 'runs' field is not an array.",
            )

        findings: list[UnifiedFinding] = []
        for run_idx, run in enumerate(runs):
            if not isinstance(run, dict):
                continue
            tool_name = run.get("tool", {}).get("driver", {}).get("name", "")
            source = source_hint or _detect_source(tool_name)
            rule_map = _extract_rule_map(run)

            results = run.get("results") or []
            for res_idx, result in enumerate(results):
                if not isinstance(result, dict):
                    continue
                try:
                    finding = self._parse_result(
                        result,
                        source=source,
                        rule_map=rule_map,
                        repo=repo,
                        commit_sha=commit_sha,
                    )
                    findings.append(finding)
                except Exception:
                    logger.warning(
                        "Skipping unparseable SARIF result run=%d idx=%d",
                        run_idx,
                        res_idx,
                        exc_info=True,
                    )
        return findings

    @staticmethod
    def _parse_result(
        result: dict[str, Any],
        *,
        source: str,
        rule_map: dict[str, dict[str, Any]],
        repo: str,
        commit_sha: str,
    ) -> UnifiedFinding:
        rule_id = str(result.get("ruleId") or "")
        rule = rule_map.get(rule_id)

        message = _text_from_message(result.get("message"))
        title = message[:200] if message else rule_id

        description = message
        if rule:
            desc_obj = rule.get("shortDescription") or rule.get("fullDescription")
            if desc_obj:
                description = _text_from_message(desc_obj)

        raw_severity = _severity_from_result(result, rule)
        normalized = normalize_severity(raw_severity)

        # Location
        locations = result.get("locations") or []
        file_path = ""
        start_line: int | None = None
        end_line: int | None = None
        start_col: int | None = None
        end_col: int | None = None

        if locations and isinstance(locations[0], dict):
            phys = locations[0].get("physicalLocation") or {}
            artifact = phys.get("artifactLocation") or {}
            file_path = str(artifact.get("uri") or "")
            region = phys.get("region") or {}
            start_line = region.get("startLine")
            end_line = region.get("endLine", start_line)
            start_col = region.get("startColumn")
            end_col = region.get("endColumn")

        # Fingerprints
        fingerprints = result.get("fingerprints") or result.get("partialFingerprints") or {}
        fp = ""
        if isinstance(fingerprints, dict):
            fp = str(next(iter(fingerprints.values()), ""))

        # Tags from rule properties
        tags: list[str] = []
        if rule:
            rule_tags = (rule.get("properties") or {}).get("tags")
            if isinstance(rule_tags, list):
                tags = [str(t) for t in rule_tags]

        # CVE/CWE extraction from tags or rule properties
        cve_id = ""
        for tag in tags:
            if tag.upper().startswith("CVE-"):
                cve_id = tag.upper()
                break

        stable_id = generate_stable_id(
            source=source,
            rule_id=rule_id,
            cve_id=cve_id,
            file_path=file_path,
            line_start=start_line,
            repo=repo,
            commit_sha=commit_sha,
        )

        return UnifiedFinding(
            id=stable_id,
            source=source,
            source_format="sarif",
            title=title,
            description=description,
            severity=raw_severity,
            normalized_severity=normalized,
            rule_id=rule_id,
            cve_id=cve_id,
            file_path=file_path,
            start_line=start_line,
            end_line=end_line,
            start_column=start_col,
            end_column=end_col,
            repo=repo,
            commit_sha=commit_sha,
            fingerprint=fp,
            tags=tuple(tags),
            raw=result,
        )
