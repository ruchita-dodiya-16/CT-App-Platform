"""Compliance evidence endpoints — Brain internal API.

POST /compliance/evidence       — collect evidence for a framework + period
POST /compliance/export         — render + sign evidence package
GET  /compliance/coverage       — per-control coverage + gap analysis
POST /compliance/ask            — natural language compliance query
POST /compliance/verify-chain   — re-verify the per-org Merkle audit chain
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from brain_api.compliance.collector import EvidenceCollector
from brain_api.compliance.renderer import EvidenceRenderer
from brain_api.compliance.signer import AttestationSigner
from brain_api.config import get_settings
from brain_api.dependencies.auth import get_jwt_claims, require_access, require_org_access
from brain_api.governance.audit import audit_writer
from brain_api.governance.rbac import maybe_enforce_channel_scope, maybe_enforce_repo_scope
from brain_api.neo4j_client import neo4j_client

router = APIRouter(prefix="/compliance", tags=["compliance"])

SUPPORTED_FRAMEWORKS = {"soc2", "iso_27001", "eu_ai_act"}


def _allowed_repos_for_claims(claims: Any) -> list[str] | None:
    if getattr(claims, "role", None) in {"admin", "service", "system"}:
        return None
    if (getattr(claims, "repo_access_mode", None) or "all").lower() != "allowlist":
        return None
    return list(getattr(claims, "repo_scopes", None) or ["__no_allowed_repos__"])


def _scope_cypher(
    cypher: str,
    claims: Any,
    *,
    node_alias: str,
) -> tuple[str, dict[str, Any]]:
    params: dict[str, Any] = {}
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims, node_alias=node_alias)
    params.update(scope_params)
    cypher, scope_params = maybe_enforce_channel_scope(cypher, claims, node_alias=node_alias)
    params.update(scope_params)
    return cypher, params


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
# Phase 2D dashboard request bodies (plan §4.1)
# ---------------------------------------------------------------------------


class CommitmentsRequest(BaseModel):
    """List CommitmentAtom evidence grouped by customer."""

    period: str = Field(default="90d", description="Window (e.g. '90d')")
    customer_id: str | None = Field(default=None, description="Optional customer filter")


class AccessReviewRequest(BaseModel):
    """List AccessGrantAtom + JitAccessAtom for an access review period."""

    period: str = Field(default="90d")
    unused_threshold_days: int = Field(
        default=60,
        ge=1,
        le=365,
        description="Grants unused for at least this many days surface as 'suggested revocations'.",
    )


class ExceptionsRequest(BaseModel):
    """List active PolicyExceptionAtom rows sorted by expires_at."""

    framework: str | None = Field(default=None, description="Optional framework filter")
    include_expired: bool = Field(default=False)


class GapsDetailRequest(BaseModel):
    """Richer-than-coverage gap report — ThreatAtoms with no evidence link."""

    framework: Literal["soc2", "iso_27001", "eu_ai_act"] = "soc2"
    since: str = Field(default="90d")


class DataFlowsRequest(BaseModel):
    """DataClassificationAtom rows overlaid on the ServiceAtom graph."""

    classification: str | None = Field(
        default=None,
        description="Optional sensitivity filter (e.g. 'pii', 'phi', 'pci', 'confidential').",
    )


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


def _first_present(*values: Any) -> Any:
    for value in values:
        if value not in (None, "", [], {}):
            return value
    return None


def _payload(obj: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(obj, dict):
        return {}
    payload = obj.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return {}
    return payload if isinstance(payload, dict) else {}


def _extract_change_ids(result: Any) -> list[str]:
    change_ids: list[str] = []
    for bundle in getattr(result, "bundles", []) or []:
        for item in getattr(bundle, "items", []) or []:
            record = getattr(item, "record", {}) or {}
            change_id = _first_present(record.get("change_id"), record.get("id"), record.get("atom_id"))
            if change_id:
                change_ids.append(str(change_id))
        for gap in getattr(bundle, "gaps", []) or []:
            if isinstance(gap, dict):
                change_id = _first_present(
                    gap.get("change_id"), gap.get("record_key"), gap.get("id"), gap.get("atom_id")
                )
                if change_id:
                    change_ids.append(str(change_id))
    return list(dict.fromkeys(change_ids))


def _normalize_deployments(deploys: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for deploy in deploys:
        if not isinstance(deploy, dict):
            continue
        payload = _payload(deploy)
        out.append(
            {
                "id": _first_present(deploy.get("id"), deploy.get("atom_id")),
                "environment": _first_present(payload.get("environment"), deploy.get("environment")),
                "state": _first_present(payload.get("state"), deploy.get("state")),
                "actor": _first_present(payload.get("actor"), deploy.get("actor")),
                "commit_sha": _first_present(payload.get("commit_sha"), deploy.get("commit_sha")),
                "completed_at": _first_present(payload.get("completed_at"), deploy.get("event_time")),
            }
        )
    return out


async def _collect_chain_of_custody(*, org_id: int, change_ids: list[str], claims: Any) -> list[dict[str, Any]]:
    if not change_ids:
        return []
    cypher = """
        MATCH (c:ChangeAtom)
        WHERE c.org_id = $org_id
          AND (c.id IN $change_ids OR c.atom_id IN $change_ids)
        OPTIONAL MATCH (c)-[:HAS_DECISION]->(decision:DecisionAtom)
        WHERE decision.org_id = $org_id
          AND (decision.kind = 'pr_open' OR decision.payload.kind = 'pr_open' OR decision.kind IS NULL)
        OPTIONAL MATCH (c)-[:HAS_REVIEW]->(review:ReviewAtom)
        WHERE review.org_id = $org_id
        OPTIONAL MATCH (c)<-[:MERGED]-(merge:MergeAtom)
        WHERE merge.org_id = $org_id
        OPTIONAL MATCH (c)<-[:FOR_CHANGE|DEPLOYS_CHANGE|HAS_DEPLOY]-(deploy:Atom)
        WHERE deploy.org_id = $org_id AND deploy.type = 'deploy'
        RETURN
            c {.id, .atom_id, .payload, .primary_owner} AS change,
            collect(DISTINCT decision {.atom_id, .actor, .kind, .payload}) AS decisions,
            collect(DISTINCT review {.atom_id, .reviewer, .verdict, .is_human, .payload}) AS reviews,
            collect(DISTINCT merge {.atom_id, .merged_by, .merge_commit_sha, .payload}) AS merges,
            collect(DISTINCT deploy {.id, .atom_id, .payload, .event_time}) AS deploys
    """
    params: dict[str, Any] = {"org_id": org_id, "change_ids": change_ids}
    cypher, scope_params = _scope_cypher(cypher, claims, node_alias="c")
    params.update(scope_params)
    client = await neo4j_client()
    try:
        rows = await client.run_read(cypher, params, require_org_filter=False)
    except Exception:
        return []

    custody: list[dict[str, Any]] = []
    for row in rows:
        change = row.get("change") or {}
        change_payload = _payload(change)
        decisions = [d for d in row.get("decisions") or [] if isinstance(d, dict) and any(d.values())]
        reviews = [r for r in row.get("reviews") or [] if isinstance(r, dict) and any(r.values())]
        merges = [m for m in row.get("merges") or [] if isinstance(m, dict) and any(m.values())]
        deployments = _normalize_deployments(
            [d for d in row.get("deploys") or [] if isinstance(d, dict) and any(d.values())]
        )
        reviewers = [_first_present(r.get("reviewer"), _payload(r).get("reviewer")) for r in reviews]
        approvers = [
            _first_present(r.get("reviewer"), _payload(r).get("reviewer"))
            for r in reviews
            if str(_first_present(r.get("verdict"), _payload(r).get("verdict")) or "").lower()
            in {"approve", "approved"}
        ]
        custody.append(
            {
                "change_id": _first_present(change.get("id"), change.get("atom_id")),
                "author": _first_present(
                    *(d.get("actor") for d in decisions),
                    change_payload.get("primary_owner"),
                    change.get("primary_owner"),
                ),
                "reviewers": list(dict.fromkeys(v for v in reviewers if v)),
                "approvers": list(dict.fromkeys(v for v in approvers if v)),
                "merged_by": _first_present(*(m.get("merged_by") for m in merges)),
                "merge_commit_sha": _first_present(*(m.get("merge_commit_sha") for m in merges)),
                "deployed_by": list(dict.fromkeys(d.get("actor") for d in deployments if d.get("actor"))),
                "deployments": deployments,
            }
        )
    return custody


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
    require_access(claims, "governance", "analyze")
    since = _parse_period(body.period)

    collector = EvidenceCollector()
    result = await collector.collect(
        org_id=org_id,
        framework=body.framework,
        since=since,
        repo_filter=body.scope,
        allowed_repos=_allowed_repos_for_claims(claims),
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
    require_access(claims, "governance", "analyze")
    since = _parse_period(body.period)

    collector = EvidenceCollector()
    result = await collector.collect(
        org_id=org_id,
        framework=body.framework,
        since=since,
        repo_filter=body.scope,
        allowed_repos=_allowed_repos_for_claims(claims),
    )
    chain_of_custody = await _collect_chain_of_custody(
        org_id=org_id,
        change_ids=_extract_change_ids(result),
        claims=claims,
    )

    renderer = EvidenceRenderer()
    rendered = await renderer.render(
        result,
        output_format=body.format,
        narratives=body.narratives,
        remediation=body.remediation,
        chain_of_custody=chain_of_custody,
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
            "chain_of_custody_count": len(chain_of_custody),
        },
        request_id=claims.request_id,
    )

    return {
        "content": rendered.content,
        "content_type": rendered.content_type,
        "format": rendered.format,
        "attestation": envelope.to_dict(),
        "chain_of_custody": chain_of_custody,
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
    require_access(claims, "governance", "read")
    since_dt = _parse_period(since)

    collector = EvidenceCollector()
    result = await collector.collect(
        org_id=org_id,
        framework=framework,
        since=since_dt,
        allowed_repos=_allowed_repos_for_claims(claims),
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
    require_access(claims, "governance", "analyze")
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
            resp = await http.post(f"{settings.BRAIN_ASSEMBLER_URL}/assemble", json=payload)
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
            summaries.append(item.get("summary") or item.get("type") or item.get("atom_id") or "evidence item")
        answer = f"Found {result_count} relevant evidence item(s): " + "; ".join(str(s) for s in summaries if s)
    if not answer:
        answer = (
            "No matching evidence was found for that question. Try narrowing to "
            "EU AI Act, SOC2, provenance, policy, or human oversight."
        )
    error = extras.get("error")
    degraded = bool(data.get("degraded") or error)
    error_text = str(error or "")
    model_unavailable = "ConnectError" in error_text or "Name or service not known" in error_text
    degraded_reason = None
    if degraded:
        degraded_reason = "narrative_model_unavailable" if model_unavailable else "compliance_ask_degraded"

    return {
        "question": body.question,
        "framework": body.framework,
        "answer": answer,
        "cypher_used": extras.get("cypher_used") or data.get("cypher_used"),
        "result_count": result_count,
        "degraded": degraded,
        "degraded_reason": degraded_reason,
        "model_unavailable": model_unavailable,
        "error": error,
        "chain_hash": chain_hash,
    }


# ---------------------------------------------------------------------------
# POST /compliance/verify-chain
# ---------------------------------------------------------------------------


@router.post("/verify-chain")
async def verify_audit_chain(
    claims: Annotated[Any, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    """Re-verify the per-org Merkle audit chain.

    Read-only against ``audit_log``; appends one row to the same chain so
    governance dashboards can prove the verification ran. Returns ``valid``,
    the number of rows verified, the head ``chain_hash`` (post-append), and
    a (capped) list of ``breaks`` if any row's ``prev_hash`` failed to match
    the cumulative hash.
    """

    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "analyze")

    # Verify against the same Postgres pool the AuditWriter uses so we never
    # see a partial write — the writer takes a per-org lock before insert.
    aw = await audit_writer()
    async with aw.pool.acquire() as conn:
        # Local import keeps the brain-api wheel free of `asyncpg` direct
        # imports outside the verifier module.
        from tools.audit_chain_verifier import verify_for_org

        result = await verify_for_org(conn, org_id)

    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/compliance/verify-chain",
        payload={
            "valid": result.valid,
            "verified_rows": result.verified_rows,
            "break_count": len(result.breaks),
        },
        request_id=claims.request_id,
    )

    return {
        "valid": result.valid,
        "verified_rows": result.verified_rows,
        "break_count": len(result.breaks),
        # Cap the break list at 25 entries — auditors only need the first
        # break to start an investigation, and a malicious payload should
        # not be able to inflate the response with 100k rows.
        "breaks": [b.to_dict() for b in result.breaks[:25]],
        # New chain_hash AFTER the verify-chain receipt was appended.
        "chain_hash": chain_hash,
        # Pre-append head; lets the caller correlate with cron output.
        "verified_chain_hash": result.chain_hash,
    }


# ---------------------------------------------------------------------------
# Phase 2D dashboard endpoints (plan §4.1)
#
# Each route is a thin Cypher walk over the (NEW) Phase 1 atom types —
# CommitmentAtom, AccessGrantAtom, JitAccessAtom, PolicyExceptionAtom,
# ThreatAtom (no evidence), DataClassificationAtom. Returning ``items``
# uniformly so the Platform proxy can wrap them without re-shaping.
# ---------------------------------------------------------------------------


def _safe_payload(node: Any) -> dict[str, Any]:
    """Convert ``payload`` (stored as JSON string or dict) to a dict."""
    if not isinstance(node, dict):
        return {}
    raw = node.get("payload")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw:
        try:
            import json as _json

            decoded = _json.loads(raw)
            return decoded if isinstance(decoded, dict) else {}
        except Exception:
            return {}
    return {}


async def _available_relationship_types(client: Any) -> set[str]:
    try:
        rows = await client.run_read(
            "CALL db.relationshipTypes() YIELD relationshipType RETURN collect(relationshipType) AS types",
            {},
            require_org_filter=False,
        )
    except Exception:
        return set()
    if not rows:
        return set()
    return {str(item) for item in (rows[0].get("types") or [])}


_COMMITMENTS_CYPHER = """
MATCH (com:Atom)
WHERE com.org_id = $org_id
  AND com.type = 'commitment'
  AND com.superseded_by IS NULL
  AND datetime(toString(coalesce(com.event_time, com.created_at))) >= datetime($since_iso)
WITH com, apoc.convert.fromJsonMap(coalesce(com.payload, '{}')) AS pl
WHERE $customer_id IS NULL OR pl.customer_id = $customer_id
OPTIONAL MATCH (cust:Atom {org_id: $org_id, type: 'customer'})
  WHERE cust.id = pl.customer_id OR pl.customer_id IS NULL
OPTIONAL MATCH (com)<-[:SATISFIES_COMMITMENT]-(ev:Atom)
RETURN com {.id, .type, .payload, .event_time, .summary, .source_system, .confidence} AS commitment,
       cust {.id, .payload} AS customer,
       collect(DISTINCT ev {.id, .type}) AS evidence_atoms
ORDER BY commitment.event_time DESC
LIMIT 500
"""

_COMMITMENTS_NO_EVIDENCE_CYPHER = """
MATCH (com:Atom)
WHERE com.org_id = $org_id
  AND com.type = 'commitment'
  AND com.superseded_by IS NULL
  AND datetime(toString(coalesce(com.event_time, com.created_at))) >= datetime($since_iso)
WITH com, apoc.convert.fromJsonMap(coalesce(com.payload, '{}')) AS pl
WHERE $customer_id IS NULL OR pl.customer_id = $customer_id
OPTIONAL MATCH (cust:Atom {org_id: $org_id, type: 'customer'})
  WHERE cust.id = pl.customer_id OR pl.customer_id IS NULL
RETURN com {.id, .type, .payload, .event_time, .summary, .source_system, .confidence} AS commitment,
       cust {.id, .payload} AS customer,
       [] AS evidence_atoms
ORDER BY commitment.event_time DESC
LIMIT 500
"""


@router.post("/commitments")
async def list_commitments(
    body: CommitmentsRequest,
    claims: Annotated[Any, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    """Return ``CommitmentAtom[]`` grouped by customer (plan §4.1 #1)."""
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    since = _parse_period(body.period)
    client = await neo4j_client()
    rel_types = await _available_relationship_types(client)
    base_cypher = _COMMITMENTS_CYPHER if "SATISFIES_COMMITMENT" in rel_types else _COMMITMENTS_NO_EVIDENCE_CYPHER
    cypher, scope_params = _scope_cypher(base_cypher, claims, node_alias="com")
    params = {"org_id": org_id, "customer_id": body.customer_id, "since_iso": since.isoformat()}
    params.update(scope_params)
    rows = await client.run_read(
        cypher,
        params,
        require_org_filter=False,
    )

    grouped: dict[str, dict[str, Any]] = {}
    items: list[dict[str, Any]] = []
    for row in rows:
        commitment = row.get("commitment") or {}
        customer = row.get("customer") or {}
        evidence_atoms = row.get("evidence_atoms") or []
        payload = _safe_payload(commitment)
        cust_payload = _safe_payload(customer)
        customer_id = (
            (customer.get("id") if isinstance(customer, dict) else None) or payload.get("customer_id") or "unknown"
        )
        evidence_count = sum(1 for e in evidence_atoms if e)
        if payload.get("status"):
            status = str(payload["status"]).lower()
        elif evidence_count >= int(payload.get("required_evidence_count", 1)):
            status = "met"
        elif evidence_count > 0:
            status = "partial"
        else:
            status = "missing"
        item = {
            "commitment_id": commitment.get("id"),
            "customer_id": customer_id,
            "customer_name": cust_payload.get("name") or cust_payload.get("display_name"),
            "title": payload.get("title") or commitment.get("summary"),
            "description": payload.get("description"),
            "framework": payload.get("framework"),
            "contract_ref": payload.get("contract_ref"),
            "evidence_status": status,
            "evidence_count": evidence_count,
            "evidence_atom_ids": [e.get("id") for e in evidence_atoms if e],
            "due_at": payload.get("due_at") or payload.get("review_at"),
            "last_evaluated_at": commitment.get("event_time"),
        }
        items.append(item)
        bucket = grouped.setdefault(
            str(customer_id),
            {
                "customer_id": customer_id,
                "customer_name": item["customer_name"],
                "commitments": [],
            },
        )
        bucket["commitments"].append(item)

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/compliance/commitments",
        payload={"period": body.period, "customer_id": body.customer_id},
        request_id=claims.request_id,
    )

    return {
        "period": body.period,
        "items": items,
        "groups": list(grouped.values()),
        "count": len(items),
        "awaiting_data": len(items) == 0,
        "message": "No commitment atoms are available for this period yet." if not items else None,
        "chain_hash": chain_hash,
        "generated_at": datetime.now(UTC).isoformat(),
    }


_ACCESS_REVIEW_CYPHER = """
MATCH (g:Atom)
WHERE g.org_id = $org_id
  AND g.type IN ['access_grant', 'jit_access']
  AND g.superseded_by IS NULL
  AND datetime(toString(coalesce(g.event_time, g.created_at))) >= datetime($since_iso)
RETURN g {.id, .type, .payload, .event_time, .summary,
          .source_system, .confidence} AS grant
ORDER BY g.event_time DESC
LIMIT 1000
"""


@router.post("/access-review")
async def list_access_review(
    body: AccessReviewRequest,
    claims: Annotated[Any, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    """Return AccessGrantAtom + JitAccessAtom for the period (plan §4.1 #2).

    Also surfaces "suggested revocations" — grants whose ``last_used_at``
    is older than ``unused_threshold_days``.
    """
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    since = _parse_period(body.period)
    client = await neo4j_client()
    cypher, scope_params = _scope_cypher(_ACCESS_REVIEW_CYPHER, claims, node_alias="g")
    params = {"org_id": org_id, "since_iso": since.isoformat()}
    params.update(scope_params)
    rows = await client.run_read(
        cypher,
        params,
        require_org_filter=False,
    )

    now = datetime.now(UTC)
    grants: list[dict[str, Any]] = []
    jit: list[dict[str, Any]] = []
    suggestions: list[dict[str, Any]] = []
    for row in rows:
        node = row.get("grant") or {}
        payload = _safe_payload(node)
        atom_type = str(node.get("type") or "")
        last_used_raw = payload.get("last_used_at") or payload.get("last_seen_at")
        last_used = None
        if isinstance(last_used_raw, str):
            try:
                last_used = datetime.fromisoformat(last_used_raw.replace("Z", "+00:00"))
            except ValueError:
                last_used = None
        item = {
            "atom_id": node.get("id"),
            "type": atom_type,
            "principal": payload.get("principal") or payload.get("user") or payload.get("actor"),
            "resource": payload.get("resource") or payload.get("scope") or payload.get("repo"),
            "permission_level": payload.get("permission_level") or payload.get("role"),
            "granted_at": payload.get("granted_at") or node.get("event_time"),
            "expires_at": payload.get("expires_at"),
            "last_used_at": last_used_raw,
            "source_system": node.get("source_system"),
            "justification": payload.get("justification") or payload.get("reason"),
        }
        if atom_type == "jit_access":
            jit.append(item)
        else:
            grants.append(item)
        if last_used is not None:
            if last_used.tzinfo is None:
                last_used = last_used.replace(tzinfo=UTC)
            unused_days = (now - last_used).days
            if unused_days >= body.unused_threshold_days:
                suggestions.append({**item, "unused_days": unused_days})

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/compliance/access-review",
        payload={
            "period": body.period,
            "unused_threshold_days": body.unused_threshold_days,
        },
        request_id=claims.request_id,
    )

    return {
        "period": body.period,
        "unused_threshold_days": body.unused_threshold_days,
        "access_grants": grants,
        "jit_access": jit,
        "suggested_revocations": suggestions,
        "count": len(grants) + len(jit),
        "chain_hash": chain_hash,
        "generated_at": now.isoformat(),
    }


_EXCEPTIONS_CYPHER = """
MATCH (e:Atom)
WHERE e.org_id = $org_id
  AND e.type = 'policy_exception'
  AND e.superseded_by IS NULL
RETURN e {.id, .type, .payload, .event_time, .summary,
          .source_system, .confidence} AS exception
ORDER BY e.event_time DESC
LIMIT 500
"""


@router.post("/exceptions")
async def list_exceptions(
    body: ExceptionsRequest,
    claims: Annotated[Any, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    """Return PolicyExceptionAtom[] sorted by expires_at (plan §4.1 #3)."""
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    client = await neo4j_client()
    cypher, scope_params = _scope_cypher(_EXCEPTIONS_CYPHER, claims, node_alias="e")
    params = {"org_id": org_id}
    params.update(scope_params)
    rows = await client.run_read(
        cypher,
        params,
        require_org_filter=False,
    )

    now = datetime.now(UTC)
    items: list[dict[str, Any]] = []
    for row in rows:
        node = row.get("exception") or {}
        payload = _safe_payload(node)
        if body.framework and payload.get("framework") and payload["framework"] != body.framework:
            continue
        expires_at_raw = payload.get("expires_at")
        expires_dt: datetime | None = None
        if isinstance(expires_at_raw, str):
            try:
                expires_dt = datetime.fromisoformat(expires_at_raw.replace("Z", "+00:00"))
            except ValueError:
                expires_dt = None
        if expires_dt is not None:
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=UTC)
            if expires_dt < now and not body.include_expired:
                continue
        items.append(
            {
                "exception_id": node.get("id"),
                "policy_id": payload.get("policy_id"),
                "policy_name": payload.get("policy_name"),
                "framework": payload.get("framework"),
                "reason": payload.get("reason") or node.get("summary"),
                "approver": payload.get("approver"),
                "scope": payload.get("scope") or payload.get("resource"),
                "expires_at": expires_at_raw,
                "is_expired": bool(expires_dt and expires_dt < now),
                "created_at": payload.get("created_at") or node.get("event_time"),
                "source_system": node.get("source_system"),
            }
        )

    # Sort ascending by expires_at so the "next-to-expire" exception leads.
    def _expires_key(it: dict[str, Any]) -> str:
        return str(it.get("expires_at") or "9999-12-31T00:00:00Z")

    items.sort(key=_expires_key)

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/compliance/exceptions",
        payload={
            "framework": body.framework,
            "include_expired": body.include_expired,
        },
        request_id=claims.request_id,
    )

    return {
        "framework": body.framework,
        "include_expired": body.include_expired,
        "items": items,
        "count": len(items),
        "chain_hash": chain_hash,
        "generated_at": now.isoformat(),
    }


_GAPS_DETAIL_CYPHER = """
MATCH (t:Atom)
WHERE t.org_id = $org_id
  AND t.type = 'threat'
  AND t.superseded_by IS NULL
  AND datetime(toString(coalesce(t.event_time, t.created_at))) >= datetime($since_iso)
OPTIONAL MATCH (t)-[:HAS_EVIDENCE|EVIDENCED_BY|MITIGATED_BY]->(ev:Atom)
OPTIONAL MATCH (t)-[:HAS_VERIFICATION]->(v:Atom)
WITH t, count(ev) AS evidence_count, count(v) AS verification_count
WHERE evidence_count = 0 AND verification_count = 0
OPTIONAL MATCH (t)-[:MAPS_TO]->(cw:Atom {type: 'cwe'})
RETURN t {.id, .type, .payload, .event_time, .summary,
          .source_system, .confidence, .change_id} AS threat,
       collect(DISTINCT cw {.id, .payload}) AS cwes
ORDER BY threat.event_time DESC
LIMIT 500
"""


@router.post("/gaps-detail")
async def list_gaps_detail(
    body: GapsDetailRequest,
    claims: Annotated[Any, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    """Return collector-backed control gaps for the same window as coverage."""
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    since = _parse_period(body.since)
    collector = EvidenceCollector()
    result = await collector.collect(
        org_id=org_id,
        framework=body.framework,
        since=since,
        allowed_repos=_allowed_repos_for_claims(claims),
    )

    items: list[dict[str, Any]] = []
    controls: list[dict[str, Any]] = []
    for bundle in result.bundles:
        control = {
            "control_id": bundle.control_id,
            "control_name": bundle.control_name,
            "severity": bundle.severity,
            "total_records": bundle.total_records,
            "compliant_records": bundle.compliant_records,
            "coverage_pct": bundle.coverage_pct,
            "gap_count": len(bundle.gaps),
            "gaps": bundle.gaps,
        }
        controls.append(control)
        for gap in bundle.gaps:
            items.append(
                {
                    "control_id": bundle.control_id,
                    "control_name": bundle.control_name,
                    "severity": bundle.severity,
                    "framework": body.framework,
                    **gap,
                }
            )

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/compliance/gaps-detail",
        payload={"framework": body.framework, "since": body.since},
        request_id=claims.request_id,
    )

    return {
        "framework": body.framework,
        "since": body.since,
        "items": items,
        "count": len(items),
        "overall_coverage_pct": result.overall_coverage_pct,
        "total_controls": result.total_controls,
        "fully_compliant_controls": result.fully_compliant_controls,
        "gap_count": result.gap_count,
        "controls": controls,
        "chain_hash": chain_hash,
        "generated_at": datetime.now(UTC).isoformat(),
    }


_DATA_FLOWS_CYPHER = """
MATCH (d:Atom)
WHERE d.org_id = $org_id
  AND d.type = 'data_classification'
  AND d.superseded_by IS NULL
OPTIONAL MATCH (d)-[:FLOWS_THROUGH|TOUCHES_DATA|STORED_IN]->(svc:Atom)
WHERE svc.type IN ['service', 'data_store', 'repo']
RETURN d {.id, .type, .payload, .event_time, .summary, .source_system} AS classification,
       collect(DISTINCT svc {.id, .type, .payload}) AS services
ORDER BY classification.event_time DESC
LIMIT 500
"""

_DATA_FLOWS_NO_SERVICES_CYPHER = """
MATCH (d:Atom)
WHERE d.org_id = $org_id
  AND d.type = 'data_classification'
  AND d.superseded_by IS NULL
RETURN d {.id, .type, .payload, .event_time, .summary, .source_system} AS classification,
       [] AS services
ORDER BY classification.event_time DESC
LIMIT 500
"""

_DATA_FLOW_REL_TYPES = frozenset({"FLOWS_THROUGH", "TOUCHES_DATA", "STORED_IN"})


def _data_flows_cypher(rel_types: set[str]) -> str:
    active = [rel for rel in sorted(_DATA_FLOW_REL_TYPES) if rel in rel_types]
    if not active:
        return _DATA_FLOWS_NO_SERVICES_CYPHER
    rel_pattern = "|".join(active)
    return f"""
MATCH (d:Atom)
WHERE d.org_id = $org_id
  AND d.type = 'data_classification'
  AND d.superseded_by IS NULL
OPTIONAL MATCH (d)-[:{rel_pattern}]->(svc:Atom)
WHERE svc.type IN ['service', 'data_store', 'repo']
RETURN d {{.id, .type, .payload, .event_time, .summary, .source_system}} AS classification,
       collect(DISTINCT svc {{.id, .type, .payload}}) AS services
ORDER BY classification.event_time DESC
LIMIT 500
"""


@router.post("/data-flows")
async def list_data_flows(
    body: DataFlowsRequest,
    claims: Annotated[Any, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    """Return DataClassificationAtom rows joined to ServiceAtoms (plan §4.1 #5)."""
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    client = await neo4j_client()
    cypher, scope_params = _scope_cypher(
        _data_flows_cypher(await _available_relationship_types(client)), claims, node_alias="d"
    )
    params = {"org_id": org_id}
    params.update(scope_params)
    rows = await client.run_read(
        cypher,
        params,
        require_org_filter=False,
    )

    items: list[dict[str, Any]] = []
    target = (body.classification or "").lower().strip()
    for row in rows:
        cls = row.get("classification") or {}
        payload = _safe_payload(cls)
        classification = str(payload.get("classification") or "").lower()
        if target and classification != target:
            continue
        services = [s for s in (row.get("services") or []) if s]
        items.append(
            {
                "atom_id": cls.get("id"),
                "classification": classification or None,
                "sensitivity": payload.get("sensitivity"),
                "data_subject": payload.get("data_subject"),
                "owner": payload.get("owner"),
                "evidence_source": payload.get("evidence_source"),
                "services": [
                    {
                        "id": s.get("id"),
                        "type": s.get("type"),
                        "name": _safe_payload(s).get("name") or _safe_payload(s).get("title"),
                    }
                    for s in services
                ],
                "service_count": len(services),
                "last_seen_at": cls.get("event_time"),
            }
        )

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/compliance/data-flows",
        payload={"classification": body.classification},
        request_id=claims.request_id,
    )

    return {
        "classification": body.classification,
        "items": items,
        "count": len(items),
        "awaiting_data": len(items) == 0,
        "message": "No data-classification atoms are available yet." if not items else None,
        "chain_hash": chain_hash,
        "generated_at": datetime.now(UTC).isoformat(),
    }
