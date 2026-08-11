"""Atom POST/GET routes.

Invariant 2: writes go to the bus, never directly to Neo4j. POST /atoms
emits to `atoms.<type>` and returns 202 Accepted with the atom id.
GET /atoms/{id} reads via RBAC-gated Cypher.
"""

from __future__ import annotations

from typing import Annotated, Any

from brain_core.atoms.types import AtomType
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_access, require_org_access
from brain_api.governance.rbac import maybe_enforce_channel_scope, maybe_enforce_repo_scope
from brain_api.governance.audit import audit_writer
from brain_api.governance.pii import get_redactor
from brain_api.graph_payload import wire_ready_record
from brain_api.metrics import ATOMS_EMITTED_TOTAL
from brain_api.neo4j_client import neo4j_client
from brain_api.redpanda_client import redpanda_producer

router = APIRouter(prefix="/atoms", tags=["atoms"])


class AtomEnvelope(BaseModel):
    """Wire shape — we don't enforce a specific atom subclass at this layer
    because clients may invent payload shapes; the extractor on the bus does
    the strict validation. We DO require the type and a few invariants."""

    org_id: int = Field(..., ge=1)
    type: AtomType
    schema_version: str = "atom.v1"
    source_system: str
    source_run_id: str | None = None
    detection_method: str = "human"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    evidence: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    change_id: str | None = None
    change_id_confidence: float = Field(default=0.0, ge=0.0, le=1.0)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def post_atom(
    body: AtomEnvelope,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    org_id = require_org_access(claims, body.org_id)
    require_access(claims, "governance", "analyze")
    # PII gate (defense in depth — extractor runs strict gate too).
    redactor = get_redactor()
    redacted_payload, hits = redactor.redact_payload(body.payload)

    topic = f"atoms.{body.type.value}"
    payload_dict = body.model_dump(mode="json")
    payload_dict["payload"] = redacted_payload
    payload_dict["org_id"] = org_id

    producer = await redpanda_producer()
    await producer.emit(topic=topic, payload=payload_dict, key=org_id)
    ATOMS_EMITTED_TOTAL.labels(atom_type=body.type.value).inc()

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/atoms",
        payload={"topic": topic, "type": body.type.value},
        request_id=claims.request_id,
        pii_redactions=hits,
    )

    return {
        "accepted": True,
        "topic": topic,
        "org_id": org_id,
        "type": body.type.value,
        "audit_chain_hash": chain_hash,
        "pii_redactions": hits,
    }


# NOTE: ``atom_id`` uses the ``:path`` converter because real atom ids contain
# slashes (e.g. ``github.com/owner/repo#123``). The ``/evidence`` route is
# declared *before* the catch-all so the greedy converter does not swallow it.
@router.get("/{atom_id:path}/evidence")
async def get_atom_evidence(
    atom_id: Annotated[str, Path(min_length=1)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    """Lazy provenance: full evidence + supersession chain. V1 §8d.2 #11."""
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    client = await neo4j_client()
    cypher = """
        MATCH (n:Atom {id: $id})
        WHERE n.org_id = $org_id
        OPTIONAL MATCH (n)<-[:REPLACED_BY*0..]-(prev:Atom)
        WHERE prev.org_id = $org_id
        WITH n, collect(DISTINCT prev {.id, .event_time, .source_system, .confidence}) AS history
        RETURN
            n.id AS id,
            n.evidence AS evidence,
            n.source_system AS source_system,
            n.source_run_id AS source_run_id,
            n.confidence AS confidence,
            history
        """
    params = {"id": atom_id, "org_id": org_id}
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims)
    params.update(scope_params)
    cypher, scope_params = maybe_enforce_channel_scope(cypher, claims)
    params.update(scope_params)
    rows = await client.run_read(cypher, params, require_org_filter=False)
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "atom not found")
    return wire_ready_record(rows[0])


@router.get("/{atom_id:path}")
async def get_atom(
    atom_id: Annotated[str, Path(min_length=1)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    client = await neo4j_client()
    cypher = """
        MATCH (n:Atom {id: $id})
        WHERE n.org_id = $org_id
        RETURN n {.*} AS atom
        LIMIT 1
        """
    params = {"id": atom_id, "org_id": org_id}
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims)
    params.update(scope_params)
    cypher, scope_params = maybe_enforce_channel_scope(cypher, claims)
    params.update(scope_params)
    rows = await client.run_read(cypher, params, require_org_filter=False)
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "atom not found")
    return wire_ready_record(rows[0]["atom"])


@router.get("")
async def list_atoms(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    type: Annotated[AtomType | None, Query()] = None,
    kind: Annotated[AtomType | None, Query()] = None,
    change_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    """Paginated list of atoms; cursor by id (ULIDs sort by time)."""
    org_id = require_org_access(claims, claims.org_id)
    require_access(claims, "governance", "read")
    atom_type = type or kind
    where_extra = []
    params: dict[str, Any] = {"org_id": org_id, "limit": limit}
    if atom_type:
        where_extra.append("n.type = $type")
        params["type"] = atom_type.value
    if change_id:
        where_extra.append("n.change_id = $change_id")
        params["change_id"] = change_id
    if cursor:
        where_extra.append("n.id > $cursor")
        params["cursor"] = cursor
    where_clause = (" AND " + " AND ".join(where_extra)) if where_extra else ""
    cypher = f"""
        MATCH (n:Atom)
        WHERE n.org_id = $org_id AND n.superseded_by IS NULL{where_clause}
        RETURN n {{.*}} AS atom
        ORDER BY n.id
        LIMIT $limit
    """
    cypher, scope_params = maybe_enforce_repo_scope(cypher, claims)
    params.update(scope_params)
    cypher, scope_params = maybe_enforce_channel_scope(cypher, claims)
    params.update(scope_params)
    client = await neo4j_client()
    rows = await client.run_read(cypher, params, require_org_filter=False)
    items = [wire_ready_record(r["atom"]) for r in rows]
    next_cursor = items[-1]["id"] if len(items) == limit else None
    return {"items": items, "next_cursor": next_cursor, "count": len(items)}
