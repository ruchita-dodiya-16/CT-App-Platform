"""Compliance evidence endpoints — Brain internal API.

POST /compliance/evidence  — collect evidence for a framework + period
POST /compliance/export    — render + sign evidence package
GET  /compliance/coverage  — per-control coverage + gap analysis
POST /compliance/ask       — natural language compliance query via assembler
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from brain_api.compliance.collector import EvidenceCollector
from brain_api.compliance.control_map import get_mappings
from brain_api.compliance.renderer import EvidenceRenderer
from brain_api.compliance.signer import AttestationSigner
from brain_api.config import get_settings
from brain_api.dependencies.auth import get_jwt_claims, require_org_access
from brain_api.governance.audit import audit_writer

router = APIRouter(prefix="/compliance", tags=["compliance"])

SUPPORTED_FRAMEWORKS = {"soc2", "iso_27001", "eu_ai_act"}


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------


class EvidenceRequest(BaseModel):
    framework: Literal["soc2", "iso_27001", "eu_ai_act"]
    scope: str | None = Field(default=None, description="Optional repo filter")
    period: str = Field(default="90d", description="Relative window (e.g. '90d') or ISO-8601 start date")


class ExportRequest(BaseModel):
    framework: Literal["soc2", "iso_27001", "eu_ai_act"]
    scope: str | None = None
    period: str = "90d"
    format: Literal["json", "csv", "html"] = "json"
    narratives: bool = False
    remediation: bool = False


class AskRequest(BaseModel):
    question: str = Field(..., min_length=5, max_length=1000)
    framework: Literal["soc2", "iso_27001", "eu_ai_act"] | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_period(period: str) -> datetime:
    """Convert a period string to a datetime start point."""
    if period.endswith("d") and period[:-1].isdigit():
        days = int(period[:-1])
        return datetime.now(UTC) - timedelta(days=days)
    try:
        return datetime.fromisoformat(period)
    except ValueError:
        return datetime.now(UTC) - timedelta(days=90)


# ---------------------------------------------------------------------------
# POST /compliance/evidence
# ---------------------------------------------------------------------------


@router.post("/evidence")
async def collect_evidence(
    body: EvidenceRequest,
    claims: Annotated[Any, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    """Collect compliance evidence for a framework and period.

    Runs control mapping Cypher queries via EvidenceCollector, returns
    evidence bundles with coverage metrics.
    """
    org_id = require_org_access(claims, claims.org_id)
    since = _parse_period(body.period)

    collector = EvidenceCollector()
    result = await collector.collect(
        org_id=org_id,
        framework=body.framework,
        since=since,
        repo_filter=body.scope,
    )

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/compliance/evidence",
        payload={
            "framework": body.framework,
            "scope": body.scope,
            "period": body.period,
        },
        request_id=claims.request_id,
    )

    return {
        "framework": result.framework,
        "since": result.since,
        "collected_at": result.collected_at,
        "overall_coverage_pct": result.overall_coverage_pct,
        "total_controls": result.total_controls,
        "fully_compliant_controls": result.fully_compliant_controls,
        "gap_count": result.gap_count,
        "bundles": [
            {
                "control_id": b.control_id,
                "control_name": b.control_name,
                "severity": b.severity,
                "total_records": b.total_records,
                "compliant_records": b.compliant_records,
                "coverage_pct": b.coverage_pct,
                "gap_count": len(b.gaps),
                "gaps": b.gaps,
                "query_elapsed_ms": b.query_elapsed_ms,
            }
            for b in result.bundles
        ],
        "chain_hash": chain_hash,
    }


# ---------------------------------------------------------------------------
# POST /compliance/export
# ---------------------------------------------------------------------------


@router.post("/export")
async def export_evidence(
    body: ExportRequest,
    claims: Annotated[Any, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    """Render a signed evidence package.

    Uses EvidenceCollector + EvidenceRenderer + AttestationSigner to produce
    a complete, tamper-evident evidence package.
    """
    org_id = require_org_access(claims, claims.org_id)
    since = _parse_period(body.period)

    collector = EvidenceCollector()
    result = await collector.collect(
        org_id=org_id,
        framework=body.framework,
        since=since,
        repo_filter=body.scope,
    )

    renderer = EvidenceRenderer()
    rendered = await renderer.render(
        result,
        output_format=body.format,
        narratives=body.narratives,
        remediation=body.remediation,
        org_id=org_id,
    )

    signer = AttestationSigner()
    envelope = await signer.sign(
        rendered=rendered,
        result=result,
        actor=claims.sub,
        request_id=claims.request_id,
    )

    aw = await audit_writer()
    await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/compliance/export",
        payload={
            "framework": body.framework,
            "format": body.format,
            "narratives": body.narratives,
            "remediation": body.remediation,
            "content_hash": envelope.content_hash,
            "chain_hash": envelope.chain_hash,
        },
        request_id=claims.request_id,
    )

    return {
        "content": rendered.content,
        "content_type": rendered.content_type,
        "format": rendered.format,
        "attestation": envelope.to_dict(),
    }


# ---------------------------------------------------------------------------
# GET /compliance/coverage
# ---------------------------------------------------------------------------


@router.get("/coverage")
async def get_coverage(
    claims: Annotated[Any, Depends(get_jwt_claims)],
    framework: Annotated[
        Literal["soc2", "iso_27001", "eu_ai_act"],
        Query(description="Compliance framework"),
    ] = "soc2",
    since: Annotated[str, Query(description="Relative window or ISO-8601")] = "90d",
    remediation: Annotated[bool, Query()] = False,
    executive: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    """Per-control pass rates and gap analysis.

    When ``remediation=true``, includes LLM gap remediation advice.
    When ``executive=true``, includes board-ready summary.
    """
    org_id = require_org_access(claims, claims.org_id)
    since_dt = _parse_period(since)

    collector = EvidenceCollector()
    result = await collector.collect(
        org_id=org_id,
        framework=framework,
        since=since_dt,
    )

    controls: list[dict[str, Any]] = []
    for b in result.bundles:
        entry: dict[str, Any] = {
            "control_id": b.control_id,
            "control_name": b.control_name,
            "severity": b.severity,
            "total_records": b.total_records,
            "compliant_records": b.compliant_records,
            "coverage_pct": b.coverage_pct,
            "gap_count": len(b.gaps),
        }
        if b.gaps:
            entry["gaps"] = b.gaps
        controls.append(entry)

    response: dict[str, Any] = {
        "framework": framework,
        "since": result.since,
        "overall_coverage_pct": result.overall_coverage_pct,
        "total_controls": result.total_controls,
        "fully_compliant_controls": result.fully_compliant_controls,
        "gap_count": result.gap_count,
        "controls": controls,
    }

    if remediation or executive:
        renderer = EvidenceRenderer()
        rendered = await renderer.render(
            result,
            output_format="json",
            remediation=remediation,
            executive=executive,
            org_id=org_id,
        )
        import json as _json

        enriched = _json.loads(rendered.content)
        if remediation and enriched.get("remediation"):
            response["remediation"] = enriched["remediation"]
        if executive and enriched.get("executive_summary"):
            response["executive_summary"] = enriched["executive_summary"]

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="GET /v1/compliance/coverage",
        payload={"framework": framework, "since": since},
        request_id=claims.request_id,
    )
    response["chain_hash"] = chain_hash
    return response


# ---------------------------------------------------------------------------
# POST /compliance/ask
# ---------------------------------------------------------------------------


@router.post("/ask")
async def ask_compliance(
    body: AskRequest,
    claims: Annotated[Any, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    """Natural language compliance query.

    Delegates to the assembler's compliance_evidence strategy which uses
    the NL query translator to convert the question into Cypher and explain
    the results.
    """
    org_id = require_org_access(claims, claims.org_id)
    settings = get_settings()

    payload = {
        "org_id": org_id,
        "strategy": "compliance_evidence",
        "actor": claims.sub,
        "inputs": {
            "kind": "nl_answer",
            "question": body.question,
            "framework": body.framework,
        },
    }

    try:
        async with httpx.AsyncClient(timeout=90.0) as http:
            resp = await http.post(
                f"{settings.BRAIN_ASSEMBLER_URL}/assemble", json=payload
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.TimeoutException:
        raise HTTPException(504, "assembler timeout") from None
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            exc.response.status_code,
            f"assembler error: {exc.response.text[:200]}",
        ) from None

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/compliance/ask",
        payload={
            "question": body.question,
            "framework": body.framework,
        },
        request_id=claims.request_id,
    )

    extras = data.get("extras") or {}
    items = data.get("items") or []
    result_count = extras.get("result_count", data.get("result_count"))
    if result_count is None:
        result_count = len(items)
    answer = extras.get("answer") or data.get("narrative") or data.get("result")
    if not answer and items:
        summaries = []
        for item in items[:5]:
            if not isinstance(item, dict):
                continue
            summaries.append(
                item.get("summary")
                or item.get("type")
                or item.get("atom_id")
                or "evidence item"
            )
        answer = (
            f"Found {result_count} relevant evidence item(s): "
            + "; ".join(str(s) for s in summaries if s)
        )
    if not answer:
        answer = (
            "No matching evidence was found for that question. Try narrowing to "
            "EU AI Act, SOC2, provenance, policy, or human oversight."
        )

    return {
        "question": body.question,
        "framework": body.framework,
        "answer": answer,
        "cypher_used": extras.get("cypher_used") or data.get("cypher_used"),
        "result_count": result_count,
        "error": extras.get("error"),
        "chain_hash": chain_hash,
    }
