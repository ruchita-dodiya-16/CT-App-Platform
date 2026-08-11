"""OSV.dev — recent vulnerabilities feed."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

import httpx
from neo4j import AsyncGraphDatabase

from extractors._framework.config import get_settings
from extractors.external._common import (
    ExternalFeedExtractor,
    base_external_atom,
)

log = logging.getLogger(__name__)

_ECOSYSTEM_MAP = {
    "pypi": "PyPI",
    "python": "PyPI",
    "npm": "npm",
    "go": "Go",
    "golang": "Go",
    "crates.io": "crates.io",
    "cargo": "crates.io",
    "maven": "Maven",
    "nuget": "NuGet",
    "packagist": "Packagist",
}


class OSVExtractor(ExternalFeedExtractor):
    name = "osv"
    feed_atom_type = "external_intel"

    def __init__(self) -> None:
        super().__init__()
        s = get_settings()
        self.feed_url = f"{s.OSV_API_BASE}/v1/query"

    async def fetch(self) -> Any:
        """Query OSV for dependencies already present in tenant graphs."""
        all_vulns: list[dict[str, Any]] = []
        packages = await self._tenant_dependency_queries()
        async with httpx.AsyncClient(timeout=30.0) as client:
            for eco, name, version in packages:
                query: dict[str, Any] = {"package": {"ecosystem": eco, "name": name}}
                if version:
                    query["version"] = version
                try:
                    resp = await client.post(self.feed_url, json=query)
                    if resp.status_code == 200:
                        all_vulns.extend(resp.json().get("vulns") or [])
                except (httpx.HTTPError, Exception):
                    log.warning("osv_package_fetch_failed", extra={"ecosystem": eco, "package": name})
                    continue
        return {"vulns": all_vulns[:500]}

    async def _tenant_dependency_queries(self) -> list[tuple[str, str, str | None]]:
        s = get_settings()
        driver = AsyncGraphDatabase.driver(
            s.NEO4J_URI, auth=(s.NEO4J_USER, s.NEO4J_PASSWORD)
        )
        rows: list[tuple[str, str, str | None]] = []
        try:
            async with driver.session() as session:
                result = await session.run(
                    """
                    MATCH (d:Atom {type: 'dependency'})
                    WHERE d.org_id > 0 AND d.name IS NOT NULL
                    RETURN DISTINCT d.ecosystem AS ecosystem, d.name AS name, d.version AS version
                    LIMIT 500
                    """
                )
                async for record in result:
                    ecosystem = _ECOSYSTEM_MAP.get(str(record["ecosystem"] or "").lower())
                    raw_name = str(record["name"] or "").strip()
                    if not ecosystem or not raw_name or raw_name.startswith("<"):
                        continue
                    name = raw_name.split("==", 1)[0].strip()
                    version = str(record["version"] or "").strip() or None
                    if version and version.startswith("<"):
                        version = None
                    rows.append((ecosystem, name, version))
        finally:
            await driver.close()
        return sorted(set(rows))

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for vuln in (payload.get("vulns") or []) if isinstance(payload, dict) else []:
            vid = vuln.get("id") or vuln.get("identifier")
            if not vid:
                continue
            severity = "medium"
            for sev in vuln.get("severity") or []:
                if sev.get("type") == "CVSS_V3":
                    raw_score = str(sev.get("score", "0")).split("/")[0]
                    try:
                        score = float(raw_score)
                    except ValueError:
                        score = 0.0
                    severity = (
                        "critical"
                        if score >= 9
                        else "high"
                        if score >= 7
                        else "medium"
                        if score >= 4
                        else "low"
                    )
                    break
            records.append(
                base_external_atom(
                    atom_id=f"osv_{vid}",
                    atom_type="external_intel",
                    source="osv",
                    confidence=0.95,
                    evidence=(vuln.get("summary") or "")[:512],
                    payload={
                        "feed": "osv",
                        "feed_id": vid,
                        "title": vuln.get("summary") or vid,
                        "summary": vuln.get("details") or vuln.get("summary"),
                        "severity": severity,
                        "cve_ids": [
                            a
                            for a in (vuln.get("aliases") or [])
                            if str(a).startswith("CVE-")
                        ],
                        "ghsa_ids": [
                            a
                            for a in (vuln.get("aliases") or [])
                            if str(a).startswith("GHSA-")
                        ],
                        "affected": vuln.get("affected") or [],
                        "published": vuln.get("published"),
                        "modified": vuln.get("modified"),
                        "references": [
                            r.get("url") for r in (vuln.get("references") or [])
                        ],
                    },
                )
            )
        return records
