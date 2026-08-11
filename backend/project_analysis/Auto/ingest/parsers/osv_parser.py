"""OSV-Scanner JSON output parser."""

from __future__ import annotations

import logging
from typing import Any

from project_analysis.Auto.ingest.errors import ParseError
from project_analysis.Auto.ingest.models import UnifiedFinding, normalize_severity
from project_analysis.Auto.ingest.stable_id import generate_stable_id

logger = logging.getLogger(__name__)


def _extract_severity(vuln: dict[str, Any]) -> str:
    """Best-effort severity from OSV vulnerability object."""
    severity_list = vuln.get("severity") or []
    for sev in severity_list:
        if not isinstance(sev, dict):
            continue
        score_str = sev.get("score", "")
        sev_type = str(sev.get("type", "")).upper()
        if sev_type == "CVSS_V3" and isinstance(score_str, str):
            try:
                score = float(score_str.split("/")[0].split(":")[-1])
                if score >= 9.0:
                    return "critical"
                if score >= 7.0:
                    return "high"
                if score >= 4.0:
                    return "medium"
                return "low"
            except (ValueError, IndexError):
                pass
    db_severity = vuln.get("database_specific", {}).get("severity")
    if isinstance(db_severity, str) and db_severity.strip():
        return db_severity.strip().lower()
    return "medium"


def _extract_ids(vuln: dict[str, Any]) -> tuple[str, str, str]:
    """Extract (osv_id, cve_id, ghsa_id) from an OSV vulnerability."""
    osv_id = str(vuln.get("id", ""))
    cve_id = ""
    ghsa_id = ""

    if osv_id.upper().startswith("CVE-"):
        cve_id = osv_id.upper()
    elif osv_id.upper().startswith("GHSA-"):
        ghsa_id = osv_id.upper()

    for alias in vuln.get("aliases") or []:
        alias_str = str(alias).upper()
        if alias_str.startswith("CVE-") and not cve_id:
            cve_id = alias_str
        elif alias_str.startswith("GHSA-") and not ghsa_id:
            ghsa_id = alias_str

    return osv_id, cve_id, ghsa_id


class OsvParser:
    """Parse OSV-Scanner JSON output."""

    def can_parse(self, data: dict[str, Any]) -> bool:
        return "results" in data and isinstance(data.get("results"), list)

    def parse(
        self,
        data: dict[str, Any],
        *,
        repo: str = "",
        commit_sha: str = "",
    ) -> list[UnifiedFinding]:
        if not self.can_parse(data):
            raise ParseError(
                source="osv",
                message="Not a valid OSV-Scanner JSON document (missing 'results' array).",
                detail={"keys": list(data.keys())[:10]},
            )

        findings: list[UnifiedFinding] = []
        results = data.get("results") or []

        for pkg_group in results:
            if not isinstance(pkg_group, dict):
                continue
            source_info = pkg_group.get("source") or {}
            source_path = str(source_info.get("path") or "") if isinstance(source_info, dict) else ""
            ecosystem_from_source = str(source_info.get("type") or "") if isinstance(source_info, dict) else ""

            packages = pkg_group.get("packages") or []
            for pkg in packages:
                if not isinstance(pkg, dict):
                    continue
                pkg_info = pkg.get("package") or {}
                pkg_name = str(pkg_info.get("name") or "")
                pkg_version = str(pkg_info.get("version") or "")
                ecosystem = str(pkg_info.get("ecosystem") or ecosystem_from_source)

                vulns = pkg.get("vulnerabilities") or []
                for vuln in vulns:
                    if not isinstance(vuln, dict):
                        continue
                    try:
                        finding = self._parse_vuln(
                            vuln,
                            pkg_name=pkg_name,
                            pkg_version=pkg_version,
                            ecosystem=ecosystem,
                            source_path=source_path,
                            repo=repo,
                            commit_sha=commit_sha,
                        )
                        findings.append(finding)
                    except Exception:
                        logger.warning(
                            "Skipping unparseable OSV vulnerability: %s",
                            vuln.get("id", "?"),
                            exc_info=True,
                        )
        return findings

    @staticmethod
    def _parse_vuln(
        vuln: dict[str, Any],
        *,
        pkg_name: str,
        pkg_version: str,
        ecosystem: str,
        source_path: str,
        repo: str,
        commit_sha: str,
    ) -> UnifiedFinding:
        osv_id, cve_id, ghsa_id = _extract_ids(vuln)
        summary = str(vuln.get("summary") or vuln.get("id") or "")
        detail = str(vuln.get("details") or summary)

        raw_severity = _extract_severity(vuln)
        normalized = normalize_severity(raw_severity)

        title = summary[:200] if summary else (cve_id or osv_id)

        stable_id = generate_stable_id(
            source="osv",
            osv_id=osv_id,
            cve_id=cve_id,
            ghsa_id=ghsa_id,
            package_name=pkg_name,
            package_version=pkg_version,
            file_path=source_path,
            repo=repo,
            commit_sha=commit_sha,
        )

        tags: list[str] = ["sca", "dependency"]
        if cve_id:
            tags.append(cve_id)
        if ecosystem:
            tags.append(ecosystem)

        return UnifiedFinding(
            id=stable_id,
            source="osv",
            source_format="osv",
            title=title,
            description=detail,
            severity=raw_severity,
            normalized_severity=normalized,
            osv_id=osv_id,
            cve_id=cve_id,
            ghsa_id=ghsa_id,
            file_path=source_path,
            package_name=pkg_name,
            package_version=pkg_version,
            ecosystem=ecosystem,
            repo=repo,
            commit_sha=commit_sha,
            tags=tuple(tags),
            raw=vuln,
        )
