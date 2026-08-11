"""Evidence renderer: transforms raw evidence bundles into auditor-readable formats.

Supported output formats:
- JSON: machine-readable for GRC platforms (Vanta, Drata, ServiceNow)
- CSV: flat export for manual audit workflows
- HTML: interactive dashboard with drill-down links

LLM-enhanced features (delegated to Brain Assembler):
- narratives=True: per-change auditor narratives via compliance_evidence strategy
- remediation=True: gap remediation steps via LLM gap advisor
- format="executive": board-ready summary prepended to the package
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from html import escape as html_escape
from typing import Any, Literal

import httpx

from brain_api.compliance.collector import CollectionResult, EvidenceBundle
from brain_api.config import get_settings
from brain_api.logging_config import get_logger

_log = get_logger(__name__)

OutputFormat = Literal["json", "csv", "html"]


class EvidenceRenderer:
    """Renders CollectionResult into auditor-readable formats."""

    def __init__(self, assembler_url: str | None = None) -> None:
        settings = get_settings()
        self._assembler_url = assembler_url or settings.BRAIN_ASSEMBLER_URL

    async def render(
        self,
        result: CollectionResult,
        *,
        output_format: OutputFormat = "json",
        narratives: bool = False,
        remediation: bool = False,
        executive: bool = False,
        chain_of_custody: list[dict[str, Any]] | None = None,
        org_id: int | None = None,
    ) -> RenderedEvidence:
        """Render a CollectionResult into the requested format.

        Args:
            result: The collection result to render.
            output_format: Target format ("json", "csv", "html").
            narratives: If True, enrich with LLM narratives via assembler.
            remediation: If True, include LLM gap remediation steps.
            executive: If True, prepend board-ready executive summary.
            chain_of_custody: Per-change custody rows for auditor export.
            org_id: Organization ID (used for assembler calls).
        """
        effective_org_id = org_id or result.org_id
        narrative_text: str | None = None
        remediation_items: list[dict[str, Any]] = []
        executive_summary: str | None = None

        if narratives:
            narrative_text = await self._fetch_narratives(result, effective_org_id)

        if remediation:
            remediation_items = await self._fetch_remediation(result, effective_org_id)

        if executive:
            executive_summary = await self._fetch_executive_summary(
                result, effective_org_id
            )

        if output_format == "json":
            content = self._render_json(
                result,
                narrative=narrative_text,
                remediation_items=remediation_items,
                executive_summary=executive_summary,
                chain_of_custody=chain_of_custody,
            )
            content_type = "application/json"
        elif output_format == "csv":
            content = self._render_csv(result)
            content_type = "text/csv"
        elif output_format == "html":
            content = self._render_html(
                result,
                narrative=narrative_text,
                remediation_items=remediation_items,
                executive_summary=executive_summary,
                chain_of_custody=chain_of_custody,
            )
            content_type = "text/html"
        else:
            content = self._render_json(result)
            content_type = "application/json"

        return RenderedEvidence(
            content=content,
            content_type=content_type,
            format=output_format,
            framework=result.framework,
            org_id=effective_org_id,
            rendered_at=datetime.now(timezone.utc).isoformat(),
        )

    # ------------------------------------------------------------------
    # JSON rendering
    # ------------------------------------------------------------------

    def _render_json(
        self,
        result: CollectionResult,
        *,
        narrative: str | None = None,
        remediation_items: list[dict[str, Any]] | None = None,
        executive_summary: str | None = None,
        chain_of_custody: list[dict[str, Any]] | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "framework": result.framework,
            "org_id": result.org_id,
            "since": result.since,
            "collected_at": result.collected_at,
            "overall_coverage_pct": result.overall_coverage_pct,
            "total_controls": result.total_controls,
            "fully_compliant_controls": result.fully_compliant_controls,
            "gap_count": result.gap_count,
            "controls": [],
        }

        if executive_summary:
            payload["executive_summary"] = executive_summary

        if narrative:
            payload["narrative"] = narrative

        if remediation_items:
            payload["remediation"] = remediation_items

        if chain_of_custody:
            payload["chain_of_custody"] = chain_of_custody

        for bundle in result.bundles:
            control_data = self._bundle_to_dict(bundle)
            payload["controls"].append(control_data)

        return json.dumps(payload, indent=2, default=str)

    # ------------------------------------------------------------------
    # CSV rendering
    # ------------------------------------------------------------------

    def _render_csv(self, result: CollectionResult) -> str:
        output = io.StringIO()
        writer = csv.writer(output)

        header = [
            "framework",
            "control_id",
            "control_name",
            "severity",
            "total_records",
            "compliant_records",
            "coverage_pct",
            "gap_count",
            "attestation_type",
        ]
        writer.writerow(header)

        for bundle in result.bundles:
            writer.writerow([
                bundle.framework,
                bundle.control_id,
                bundle.control_name,
                bundle.severity,
                bundle.total_records,
                bundle.compliant_records,
                bundle.coverage_pct,
                len(bundle.gaps),
                bundle.attestation_type,
            ])

        return output.getvalue()

    # ------------------------------------------------------------------
    # HTML rendering
    # ------------------------------------------------------------------

    def _render_html(
        self,
        result: CollectionResult,
        *,
        narrative: str | None = None,
        remediation_items: list[dict[str, Any]] | None = None,
        executive_summary: str | None = None,
        chain_of_custody: list[dict[str, Any]] | None = None,
    ) -> str:
        rows_html = ""
        for bundle in result.bundles:
            status_class = "compliant" if bundle.coverage_pct >= 100 else "gap"
            rows_html += (
                f"<tr class='{status_class}'>"
                f"<td>{html_escape(bundle.control_id)}</td>"
                f"<td>{html_escape(bundle.control_name)}</td>"
                f"<td>{html_escape(bundle.severity)}</td>"
                f"<td>{bundle.total_records}</td>"
                f"<td>{bundle.compliant_records}</td>"
                f"<td>{bundle.coverage_pct}%</td>"
                f"<td>{len(bundle.gaps)}</td>"
                f"<td>{html_escape(bundle.attestation_type)}</td>"
                f"</tr>\n"
            )

        executive_section = ""
        if executive_summary:
            executive_section = (
                f"<section class='executive'><h2>Executive Summary</h2>"
                f"<p>{html_escape(executive_summary)}</p></section>"
            )

        narrative_section = ""
        if narrative:
            narrative_section = (
                f"<section class='narrative'><h2>Evidence Narrative</h2>"
                f"<p>{html_escape(narrative)}</p></section>"
            )

        remediation_section = ""
        if remediation_items:
            items_html = "".join(
                f"<li><strong>{html_escape(str(item.get('control_id', '')))}</strong>: "
                f"{html_escape(str(item.get('advice', '')))}</li>"
                for item in remediation_items
            )
            remediation_section = (
                f"<section class='remediation'><h2>Gap Remediation</h2>"
                f"<ul>{items_html}</ul></section>"
            )

        custody_section = ""
        if chain_of_custody:
            custody_rows = "".join(
                "<tr>"
                f"<td>{html_escape(str(item.get('change_id') or ''))}</td>"
                f"<td>{html_escape(str(item.get('author') or 'Not recorded'))}</td>"
                f"<td>{html_escape(', '.join(item.get('reviewers') or []) or 'Not recorded')}</td>"
                f"<td>{html_escape(', '.join(item.get('approvers') or []) or 'Not recorded')}</td>"
                f"<td>{html_escape(str(item.get('merged_by') or 'Not recorded'))}</td>"
                f"<td>{html_escape(', '.join(item.get('deployed_by') or []) or 'Not recorded')}</td>"
                f"<td>{html_escape(', '.join(d.get('environment') for d in item.get('deployments') or [] if d.get('environment')) or 'Not recorded')}</td>"
                "</tr>\n"
                for item in chain_of_custody
            )
            custody_section = (
                "<section class='custody'><h2>Chain of Custody</h2>"
                "<table><thead><tr>"
                "<th>Change</th><th>Author</th><th>Reviewers</th><th>Approvers</th>"
                "<th>Merged By</th><th>Deployed By</th><th>Environment</th>"
                "</tr></thead><tbody>"
                f"{custody_rows}"
                "</tbody></table></section>"
            )

        return _HTML_TEMPLATE.format(
            framework=html_escape(result.framework),
            org_id=result.org_id,
            since=html_escape(result.since),
            collected_at=html_escape(result.collected_at),
            overall_coverage=result.overall_coverage_pct,
            total_controls=result.total_controls,
            gap_count=result.gap_count,
            rows=rows_html,
            executive_section=executive_section,
            narrative_section=narrative_section,
            remediation_section=remediation_section,
            custody_section=custody_section,
        )

    # ------------------------------------------------------------------
    # Assembler delegation
    # ------------------------------------------------------------------

    async def _fetch_narratives(
        self, result: CollectionResult, org_id: int
    ) -> str | None:
        """Delegate to the assembler's compliance_evidence strategy for narratives."""
        payload = {
            "org_id": org_id,
            "strategy": "compliance_evidence",
            "params": {
                "kind": "evidence",
                "framework": result.framework,
                "since": result.since,
                "bundles_summary": [
                    {
                        "control_id": b.control_id,
                        "control_name": b.control_name,
                        "coverage_pct": b.coverage_pct,
                        "total_records": b.total_records,
                        "sample_records": [
                            item.record for item in b.items[:5]
                        ],
                    }
                    for b in result.bundles
                ],
            },
        }
        return await self._assembler_request(payload)

    async def _fetch_remediation(
        self, result: CollectionResult, org_id: int
    ) -> list[dict[str, Any]]:
        """Fetch LLM gap remediation from assembler."""
        gaps_summary = []
        for bundle in result.bundles:
            if bundle.gaps:
                gaps_summary.append({
                    "control_id": bundle.control_id,
                    "control_name": bundle.control_name,
                    "severity": bundle.severity,
                    "gaps": bundle.gaps[:10],
                })

        if not gaps_summary:
            return []

        payload = {
            "org_id": org_id,
            "strategy": "compliance_evidence",
            "params": {
                "kind": "gap",
                "framework": result.framework,
                "gaps": gaps_summary,
            },
        }
        raw = await self._assembler_request(payload)
        if raw:
            try:
                return json.loads(raw) if isinstance(raw, str) else []
            except (json.JSONDecodeError, TypeError):
                return [{"control_id": "all", "advice": raw}]
        return []

    async def _fetch_executive_summary(
        self, result: CollectionResult, org_id: int
    ) -> str | None:
        """Fetch LLM executive summary from assembler."""
        payload = {
            "org_id": org_id,
            "strategy": "compliance_evidence",
            "params": {
                "kind": "executive",
                "framework": result.framework,
                "since": result.since,
                "overall_coverage_pct": result.overall_coverage_pct,
                "total_controls": result.total_controls,
                "fully_compliant_controls": result.fully_compliant_controls,
                "gap_count": result.gap_count,
            },
        }
        return await self._assembler_request(payload)

    async def _assembler_request(self, payload: dict[str, Any]) -> str | None:
        """POST to the assembler's /assemble endpoint."""
        url = f"{self._assembler_url}/assemble"
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                return data.get("narrative") or data.get("result")
        except Exception as exc:
            _log.warning(
                "renderer.assembler_error",
                url=url,
                error=str(exc),
            )
            return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _bundle_to_dict(bundle: EvidenceBundle) -> dict[str, Any]:
        return {
            "control_id": bundle.control_id,
            "control_name": bundle.control_name,
            "description": bundle.description,
            "severity": bundle.severity,
            "attestation_type": bundle.attestation_type,
            "total_records": bundle.total_records,
            "compliant_records": bundle.compliant_records,
            "coverage_pct": bundle.coverage_pct,
            "gaps": bundle.gaps,
            "items": [
                {
                    "record": item.record,
                    "has_required_fields": item.has_required_fields,
                    "missing_fields": item.missing_fields,
                }
                for item in bundle.items
            ],
        }


class RenderedEvidence:
    """Container for rendered evidence output."""

    __slots__ = ("content", "content_type", "format", "framework", "org_id", "rendered_at")

    def __init__(
        self,
        *,
        content: str,
        content_type: str,
        format: str,
        framework: str,
        org_id: int,
        rendered_at: str,
    ) -> None:
        self.content = content
        self.content_type = content_type
        self.format = format
        self.framework = framework
        self.org_id = org_id
        self.rendered_at = rendered_at


_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Compliance Evidence — {framework}</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 2rem; color: #1a1a2e; }}
  h1 {{ color: #16213e; }}
  .meta {{ color: #555; margin-bottom: 1.5rem; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 1rem; }}
  th, td {{ border: 1px solid #ddd; padding: 0.5rem 0.75rem; text-align: left; }}
  th {{ background: #16213e; color: #fff; }}
  tr.compliant td {{ background: #e8f5e9; }}
  tr.gap td {{ background: #fff3e0; }}
  .executive, .narrative, .remediation, .custody {{ margin-top: 2rem; padding: 1rem; border-left: 4px solid #16213e; background: #f8f9fa; }}
</style>
</head>
<body>
<h1>Compliance Evidence Report — {framework}</h1>
<div class="meta">
  <p>Organization: {org_id} | Since: {since} | Collected: {collected_at}</p>
  <p>Overall Coverage: <strong>{overall_coverage}%</strong> | Controls: {total_controls} | Gaps: {gap_count}</p>
</div>
{executive_section}
{narrative_section}
{custody_section}
<table>
<thead><tr>
  <th>Control ID</th><th>Name</th><th>Severity</th>
  <th>Total</th><th>Compliant</th><th>Coverage</th><th>Gaps</th><th>Attestation</th>
</tr></thead>
<tbody>
{rows}
</tbody>
</table>
{remediation_section}
</body>
</html>"""
