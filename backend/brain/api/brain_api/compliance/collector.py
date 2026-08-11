"""Evidence collector: traverses the Brain graph using control mappings.

For each ControlMapping, the collector runs the parameterized Cypher query
against Neo4j, filters by org_id/time_window/optional repo scope, computes
coverage metrics, identifies gaps, and returns structured EvidenceBundle
objects per control.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from brain_api.compliance.control_map import (
    ControlMapping,
    get_mappings,
)
from brain_api.logging_config import get_logger
from brain_api.repositories.neo4j_repository import Neo4jClient, neo4j_client

_log = get_logger(__name__)


@dataclass
class EvidenceItem:
    """A single row of evidence for a control."""

    record: dict[str, Any]
    has_required_fields: bool
    missing_fields: list[str] = field(default_factory=list)


@dataclass
class EvidenceBundle:
    """Aggregated evidence for a single compliance control."""

    framework: str
    control_id: str
    control_name: str
    description: str
    severity: str
    attestation_type: str
    items: list[EvidenceItem] = field(default_factory=list)
    total_records: int = 0
    compliant_records: int = 0
    coverage_pct: float = 0.0
    gaps: list[dict[str, Any]] = field(default_factory=list)
    collected_at: str = ""
    query_elapsed_ms: int = 0


@dataclass
class CollectionResult:
    """Overall collection result across all controls for a framework."""

    org_id: int
    framework: str
    since: str
    collected_at: str
    bundles: list[EvidenceBundle] = field(default_factory=list)
    overall_coverage_pct: float = 0.0
    total_controls: int = 0
    fully_compliant_controls: int = 0
    gap_count: int = 0


class EvidenceCollector:
    """Collects compliance evidence by executing control mapping Cypher queries."""

    def __init__(self, client: Neo4jClient | None = None) -> None:
        self._client = client

    async def _get_client(self) -> Neo4jClient:
        if self._client is None:
            self._client = await neo4j_client()
        return self._client

    async def collect(
        self,
        *,
        org_id: int,
        framework: str,
        since: datetime | None = None,
        repo_filter: str | None = None,
        control_ids: list[str] | None = None,
        concurrency: int = 5,
    ) -> CollectionResult:
        """Collect evidence for all controls in a framework.

        Args:
            org_id: Organization ID for tenant isolation.
            framework: One of "soc2", "iso_27001", "eu_ai_act".
            since: Start of evidence window (defaults to 90 days ago).
            repo_filter: Optional repo name/path to scope evidence.
            control_ids: Optional subset of control IDs to collect.
            concurrency: Max parallel Neo4j queries.
        """
        if since is None:
            since = datetime.now(timezone.utc) - timedelta(days=90)

        since_iso = since.isoformat()
        collected_at = datetime.now(timezone.utc).isoformat()

        mappings = get_mappings(framework)
        if control_ids:
            mappings = [m for m in mappings if m.control_id in control_ids]

        semaphore = asyncio.Semaphore(concurrency)
        tasks = [
            self._collect_single(
                mapping=m,
                org_id=org_id,
                since_iso=since_iso,
                repo_filter=repo_filter,
                semaphore=semaphore,
            )
            for m in mappings
        ]
        bundles = await asyncio.gather(*tasks)

        fully_compliant = sum(1 for b in bundles if b.coverage_pct >= 100.0)
        total_gaps = sum(len(b.gaps) for b in bundles)
        overall_coverage = sum(b.coverage_pct for b in bundles) / len(bundles) if bundles else 0.0

        result = CollectionResult(
            org_id=org_id,
            framework=framework,
            since=since_iso,
            collected_at=collected_at,
            bundles=list(bundles),
            overall_coverage_pct=round(overall_coverage, 2),
            total_controls=len(bundles),
            fully_compliant_controls=fully_compliant,
            gap_count=total_gaps,
        )

        _log.info(
            "evidence.collected",
            org_id=org_id,
            framework=framework,
            controls=len(bundles),
            coverage_pct=result.overall_coverage_pct,
            gaps=total_gaps,
        )
        return result

    async def _collect_single(
        self,
        *,
        mapping: ControlMapping,
        org_id: int,
        since_iso: str,
        repo_filter: str | None,
        semaphore: asyncio.Semaphore,
    ) -> EvidenceBundle:
        """Run a single control mapping's Cypher and compute coverage."""
        import time

        client = await self._get_client()
        params: dict[str, Any] = {"org_id": org_id, "since_iso": since_iso}
        if repo_filter:
            params["repo_filter"] = repo_filter

        bundle = EvidenceBundle(
            framework=mapping.framework,
            control_id=mapping.control_id,
            control_name=mapping.control_name,
            description=mapping.description,
            severity=mapping.severity,
            attestation_type=mapping.attestation_type,
            collected_at=datetime.now(timezone.utc).isoformat(),
        )

        start = time.perf_counter()
        async with semaphore:
            try:
                rows = await client.run_read(
                    mapping.cypher_query,
                    params,
                    require_org_filter=True,
                )
            except Exception as exc:
                _log.error(
                    "evidence.query_failed",
                    framework=mapping.framework,
                    control_id=mapping.control_id,
                    error=str(exc),
                )
                bundle.gaps.append(
                    {
                        "type": "query_error",
                        "control_id": mapping.control_id,
                        "error": str(exc),
                    }
                )
                return bundle

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        bundle.query_elapsed_ms = elapsed_ms

        items: list[EvidenceItem] = []
        compliant_count = 0

        for row in rows:
            missing = [f for f in mapping.required_fields if row.get(f) is None]
            has_all = len(missing) == 0
            if has_all:
                compliant_count += 1
            else:
                bundle.gaps.append(
                    {
                        "type": "missing_fields",
                        "control_id": mapping.control_id,
                        "record_key": _extract_record_key(row),
                        "missing_fields": missing,
                    }
                )

            items.append(
                EvidenceItem(
                    record=row,
                    has_required_fields=has_all,
                    missing_fields=missing,
                )
            )

        bundle.items = items
        bundle.total_records = len(items)
        bundle.compliant_records = compliant_count
        bundle.coverage_pct = round((compliant_count / len(items)) * 100, 2) if items else 0.0

        return bundle

    async def collect_all_frameworks(
        self,
        *,
        org_id: int,
        since: datetime | None = None,
        repo_filter: str | None = None,
    ) -> list[CollectionResult]:
        """Collect evidence for all supported frameworks."""
        frameworks = ["soc2", "iso_27001", "eu_ai_act"]
        results = await asyncio.gather(
            *[
                self.collect(
                    org_id=org_id,
                    framework=fw,
                    since=since,
                    repo_filter=repo_filter,
                )
                for fw in frameworks
            ]
        )
        return list(results)


def _extract_record_key(row: dict[str, Any]) -> str:
    """Best-effort extract of a primary identifier from a row."""
    for key in ("change_id", "provenance_id", "verification_id", "policy_id", "atom_id"):
        if row.get(key):
            return str(row[key])
    return "unknown"
