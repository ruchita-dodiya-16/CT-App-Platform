"""Neo4j writer used by extractors. Idempotent MERGE by (org_id, id)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from neo4j import AsyncDriver, AsyncGraphDatabase

from extractors._framework.config import get_settings


def _neo4j_datetime_string(value: Any) -> str:
    """Neo4j ``datetime()`` needs an ISO-8601 temporal string, not epoch ms."""
    now = datetime.now(UTC)
    if value is None:
        return now.isoformat()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat()
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, UTC).isoformat()
    s = str(value).strip()
    if not s or s == "None":
        return now.isoformat()
    if s.isdigit():
        iv = int(s)
        tsf = iv / 1000.0 if iv > 10**12 else float(iv)
        return datetime.fromtimestamp(tsf, UTC).isoformat()
    try:
        fv = float(s)
        if fv > 1e12:
            fv /= 1000.0
        return datetime.fromtimestamp(fv, UTC).isoformat()
    except ValueError:
        pass
    if "T" not in s:
        s = s.replace(" ", "T", 1)
    if "+" not in s and "Z" not in s and s[-1].isdigit():
        s += "Z"
    return s


class Neo4jWriter:
    def __init__(self) -> None:
        self._driver: AsyncDriver | None = None

    async def start(self) -> None:
        s = get_settings()
        self._driver = AsyncGraphDatabase.driver(
            s.NEO4J_URI,
            auth=(s.NEO4J_USER, s.NEO4J_PASSWORD),
            max_connection_pool_size=20,
        )
        await self._driver.verify_connectivity()

    @property
    def driver(self) -> AsyncDriver:
        if self._driver is None:
            raise RuntimeError("Neo4jWriter not started")
        return self._driver

    async def merge_atoms(self, atoms: list[dict[str, Any]], *, label: str) -> int:
        """MERGE on (org_id, id) for idempotency. Sets all atom props.
        Also tags every node with the generic `:Atom` label so cross-type
        scans hit the (org_id, type) composite index.
        """
        if not atoms:
            return 0
        # Pre-clean serializable params.
        cleaned = []
        for a in atoms:
            vt = a.get("valid_to")
            pl = a.get("payload") or {}
            atom_type = str(a.get("type", ""))
            # Neo4j property maps cannot hold arbitrarily nested maps / list-of-maps.
            # Store full payload as JSON string; denormalize common facets for Cypher filters.
            payload_json = json.dumps(pl, default=str)
            path_val = pl.get("path")
            path_s = path_val if isinstance(path_val, str) else None
            name_val = pl.get("name") or pl.get("title")
            name_s = name_val if isinstance(name_val, str) else None
            version_val = pl.get("version")
            if not version_val and atom_type == "policy":
                version_val = "1.0"
            version_s = version_val if isinstance(version_val, str) else None
            ecosystem_val = pl.get("ecosystem")
            ecosystem_s = ecosystem_val if isinstance(ecosystem_val, str) else None
            repo_val = pl.get("repo") or pl.get("repo_full_name")
            repo_s = repo_val if isinstance(repo_val, str) else None
            repo_name_val = pl.get("repo_name") or repo_val
            repo_name_s = repo_name_val if isinstance(repo_name_val, str) else None
            cleaned.append(
                {
                    "id": a["id"],
                    "atom_id": a.get("atom_id") or a["id"],
                    "org_id": int(a["org_id"]),
                    "type": atom_type,
                    "schema_version": a.get("schema_version", "atom.v1"),
                    "created_at": _neo4j_datetime_string(
                        a.get("created_at") or a.get("event_time")
                    ),
                    "event_time": _neo4j_datetime_string(a.get("event_time")),
                    "ingest_time": _neo4j_datetime_string(a.get("ingest_time")),
                    "valid_from": _neo4j_datetime_string(a.get("valid_from")),
                    "valid_to": _neo4j_datetime_string(vt) if vt else None,
                    "superseded_by": a.get("superseded_by"),
                    "source_system": a.get("source_system", ""),
                    "source_run_id": a.get("source_run_id"),
                    "detection_method": a.get("detection_method", "deterministic"),
                    "confidence": float(a.get("confidence", 1.0)),
                    "evidence": a.get("evidence"),
                    "change_id": a.get("change_id"),
                    "change_id_confidence": float(a.get("change_id_confidence", 0.0)),
                    "summary": pl.get("summary") or pl.get("title"),
                    "title": pl.get("title"),
                    "payload": payload_json,
                    "status": pl.get("status"),
                    "primary_owner": pl.get("primary_owner"),
                    "readiness_band": pl.get("readiness_band"),
                    # Denormalized primitives for Cypher queries.
                    "name": name_s,
                    "version": version_s,
                    "ecosystem": ecosystem_s,
                    "repo": repo_s,
                    "repo_name": repo_name_s,
                    "repo_full_name": repo_s,
                    "path": path_s,
                    "files_json": json.dumps(pl.get("files") or []),
                    "scope_paths_json": json.dumps(pl.get("scope_paths") or []),
                    "affected_services_json": json.dumps(
                        pl.get("affected_services") or []
                    ),
                    "affected_paths_json": json.dumps(pl.get("affected_paths") or []),
                    "known_cves_json": json.dumps(pl.get("known_cves") or []),
                    "severity": pl.get("severity"),
                    # Compliance/provenance primitives used by Brain API mappings.
                    "description": pl.get("description") or pl.get("summary"),
                    "verdict": a.get("verdict") or pl.get("verdict"),
                    "score": a.get("score") or pl.get("score"),
                    "reasons": json.dumps(pl.get("reasons") or [], default=str),
                    "explain_narrative": pl.get("explain_narrative"),
                    "agent_id": a.get("agent_id") or pl.get("agent_id"),
                    "agent_kind": a.get("agent_kind") or pl.get("agent_kind") or pl.get("kind"),
                    "agent_version": a.get("agent_version") or pl.get("agent_version") or pl.get("version"),
                    "trigger": pl.get("trigger"),
                    "trigger_ref": pl.get("trigger_ref"),
                    "prompt_template_hash": pl.get("prompt_template_hash"),
                    "prompt_template_version": pl.get("prompt_template_version"),
                    "model_id": pl.get("model_id"),
                    "retrieval_strategy": pl.get("retrieval_strategy"),
                    "output_kind": pl.get("output_kind"),
                    "output_hash": pl.get("output_hash"),
                    "output_summary": pl.get("output_summary"),
                    "human_reviewer": pl.get("human_reviewer"),
                    "human_verdict": pl.get("human_verdict"),
                    "oversight_model": pl.get("oversight_model"),
                    "latency_ms": pl.get("latency_ms"),
                    "input_tokens": pl.get("input_tokens"),
                    "output_tokens": pl.get("output_tokens"),
                    "cost_usd": pl.get("cost_usd"),
                    "reviewer": pl.get("reviewer"),
                    "is_human": pl.get("is_human"),
                    "review_duration_ms": pl.get("review_duration_ms"),
                }
            )
        # Note: label is interpolated server-side via APOC if available, or
        # we fall back to a simple per-label query. We use APOC if present.
        cypher = f"""
            UNWIND $rows AS row
            MERGE (n:Atom:{label} {{id: row.id, org_id: row.org_id}})
            ON CREATE SET
                n.atom_id = row.atom_id,
                n.type = row.type,
                n.schema_version = row.schema_version,
                n.created_at = datetime(row.created_at),
                n.event_time = datetime(row.event_time),
                n.ingest_time = datetime(row.ingest_time),
                n.valid_from = datetime(row.valid_from),
                n.valid_to = CASE WHEN row.valid_to IS NULL THEN NULL
                                  ELSE datetime(row.valid_to) END,
                n.superseded_by = row.superseded_by,
                n.source_system = row.source_system,
                n.source_run_id = row.source_run_id,
                n.detection_method = row.detection_method,
                n.confidence = row.confidence,
                n.evidence = row.evidence,
                n.change_id = row.change_id,
                n.change_id_confidence = row.change_id_confidence,
                n.summary = row.summary,
                n.title = row.title,
                n.payload = row.payload,
                n.status = row.status,
                n.primary_owner = row.primary_owner,
                n.readiness_band = row.readiness_band,
                n.name = row.name,
                n.version = row.version,
                n.ecosystem = row.ecosystem,
                n.repo = row.repo,
                n.repo_name = row.repo_name,
                n.repo_full_name = row.repo_full_name,
                n.path = row.path,
                n.files_json = row.files_json,
                n.scope_paths_json = row.scope_paths_json,
                n.affected_services_json = row.affected_services_json,
                n.affected_paths_json = row.affected_paths_json,
                n.known_cves_json = row.known_cves_json,
                n.severity = row.severity,
                n.description = row.description,
                n.verdict = row.verdict,
                n.score = row.score,
                n.reasons = row.reasons,
                n.explain_narrative = row.explain_narrative,
                n.agent_id = row.agent_id,
                n.agent_kind = row.agent_kind,
                n.agent_version = row.agent_version,
                n.trigger = row.trigger,
                n.trigger_ref = row.trigger_ref,
                n.prompt_template_hash = row.prompt_template_hash,
                n.prompt_template_version = row.prompt_template_version,
                n.model_id = row.model_id,
                n.retrieval_strategy = row.retrieval_strategy,
                n.output_kind = row.output_kind,
                n.output_hash = row.output_hash,
                n.output_summary = row.output_summary,
                n.human_reviewer = row.human_reviewer,
                n.human_verdict = row.human_verdict,
                n.oversight_model = row.oversight_model,
                n.latency_ms = row.latency_ms,
                n.input_tokens = row.input_tokens,
                n.output_tokens = row.output_tokens,
                n.cost_usd = row.cost_usd,
                n.reviewer = row.reviewer,
                n.is_human = row.is_human,
                n.review_duration_ms = row.review_duration_ms
            ON MATCH SET
                n.atom_id = coalesce(n.atom_id, row.atom_id),
                n.created_at = coalesce(n.created_at, datetime(row.created_at)),
                n.confidence = CASE WHEN row.confidence > coalesce(n.confidence, 0.0)
                                    THEN row.confidence ELSE n.confidence END,
                n.change_id = coalesce(n.change_id, row.change_id),
                n.change_id_confidence = CASE
                    WHEN row.change_id_confidence > coalesce(n.change_id_confidence, 0.0)
                    THEN row.change_id_confidence ELSE n.change_id_confidence END,
                n.payload = row.payload,
                n.status = coalesce(row.status, n.status),
                n.primary_owner = coalesce(row.primary_owner, n.primary_owner),
                n.readiness_band = coalesce(row.readiness_band, n.readiness_band),
                n.summary = coalesce(row.summary, n.summary),
                n.title = coalesce(row.title, n.title),
                n.name = coalesce(row.name, n.name),
                n.version = coalesce(row.version, n.version),
                n.ecosystem = coalesce(row.ecosystem, n.ecosystem),
                n.repo = coalesce(row.repo, n.repo),
                n.repo_name = coalesce(row.repo_name, n.repo_name),
                n.repo_full_name = coalesce(row.repo_full_name, n.repo_full_name),
                n.path = coalesce(row.path, n.path),
                n.files_json = CASE WHEN row.files_json <> '[]' OR n.files_json IS NULL
                    THEN row.files_json ELSE n.files_json END,
                n.scope_paths_json = CASE WHEN row.scope_paths_json <> '[]' OR n.scope_paths_json IS NULL
                    THEN row.scope_paths_json ELSE n.scope_paths_json END,
                n.affected_services_json = CASE WHEN row.affected_services_json <> '[]' OR n.affected_services_json IS NULL
                    THEN row.affected_services_json ELSE n.affected_services_json END,
                n.affected_paths_json = CASE WHEN row.affected_paths_json <> '[]' OR n.affected_paths_json IS NULL
                    THEN row.affected_paths_json ELSE n.affected_paths_json END,
                n.known_cves_json = CASE WHEN row.known_cves_json <> '[]' OR n.known_cves_json IS NULL
                    THEN row.known_cves_json ELSE n.known_cves_json END,
                n.severity = coalesce(row.severity, n.severity),
                n.description = coalesce(row.description, n.description),
                n.verdict = coalesce(row.verdict, n.verdict),
                n.score = coalesce(row.score, n.score),
                n.reasons = coalesce(row.reasons, n.reasons),
                n.explain_narrative = coalesce(row.explain_narrative, n.explain_narrative),
                n.agent_id = coalesce(row.agent_id, n.agent_id),
                n.agent_kind = coalesce(row.agent_kind, n.agent_kind),
                n.agent_version = coalesce(row.agent_version, n.agent_version),
                n.trigger = coalesce(row.trigger, n.trigger),
                n.trigger_ref = coalesce(row.trigger_ref, n.trigger_ref),
                n.prompt_template_hash = coalesce(row.prompt_template_hash, n.prompt_template_hash),
                n.prompt_template_version = coalesce(row.prompt_template_version, n.prompt_template_version),
                n.model_id = coalesce(row.model_id, n.model_id),
                n.retrieval_strategy = coalesce(row.retrieval_strategy, n.retrieval_strategy),
                n.output_kind = coalesce(row.output_kind, n.output_kind),
                n.output_hash = coalesce(row.output_hash, n.output_hash),
                n.output_summary = coalesce(row.output_summary, n.output_summary),
                n.human_reviewer = coalesce(row.human_reviewer, n.human_reviewer),
                n.human_verdict = coalesce(row.human_verdict, n.human_verdict),
                n.oversight_model = coalesce(row.oversight_model, n.oversight_model),
                n.latency_ms = coalesce(row.latency_ms, n.latency_ms),
                n.input_tokens = coalesce(row.input_tokens, n.input_tokens),
                n.output_tokens = coalesce(row.output_tokens, n.output_tokens),
                n.cost_usd = coalesce(row.cost_usd, n.cost_usd),
                n.reviewer = coalesce(row.reviewer, n.reviewer),
                n.is_human = coalesce(row.is_human, n.is_human),
                n.review_duration_ms = coalesce(row.review_duration_ms, n.review_duration_ms)
        """
        async with self.driver.session() as session:
            result = await session.run(cypher, {"rows": cleaned})
            summary = await result.consume()
            return summary.counters.nodes_created

    async def set_embedding(
        self, *, atom_id: str, org_id: int, embedding: list[float]
    ) -> None:
        """Store a vector on an existing atom node for the HNSW index."""
        async with self.driver.session() as session:
            await session.run(
                "MATCH (n:Atom {id: $id, org_id: $org_id}) SET n.embedding = $vec",
                {"id": atom_id, "org_id": org_id, "vec": embedding},
            )

    async def close(self) -> None:
        if self._driver:
            await self._driver.close()
            self._driver = None
