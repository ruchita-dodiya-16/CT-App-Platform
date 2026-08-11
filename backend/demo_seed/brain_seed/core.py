"""Brain industry-pack seeding orchestration.

This module is intentionally small and service-lazy: importing it never opens a
database or Neo4j connection.  ``seed_industry_brain(..., dry_run=True)`` builds
the exact scoped reset and seed actions an orchestrator can inspect without any
running services.  Non-dry runs currently execute the compact Neo4j writes and
leave Postgres/Postgres-brain work as explicit hooks in the returned plan.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import yaml
except Exception:  # pragma: no cover - reported when a pack is loaded
    yaml = None  # type: ignore[assignment]


DEMO_SOURCE_SYSTEM = "demo_seed.brain_seed"
DEFAULT_NEO4J_URI = "bolt://localhost:7687"
DEFAULT_NEO4J_USER = "neo4j"

_DEMO_DIR = Path(__file__).resolve().parents[1]
INDUSTRIES_DIR = _DEMO_DIR / "industries"


@dataclass
class BrainSeedAction:
    """One service action in a Brain seed plan."""

    system: str
    verb: str
    target: str
    params: dict[str, Any] = field(default_factory=dict)
    statement: str | None = None
    status: str = "planned"
    message: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "system": self.system,
            "verb": self.verb,
            "target": self.target,
            "params": self.params,
            "statement": self.statement,
            "status": self.status,
            "message": self.message,
        }


@dataclass
class BrainSeedPlan:
    """Dry-run friendly plan returned by ``seed_industry_brain``."""

    industry: str
    org_id: int
    pack_path: str
    id_prefix: str
    reset: bool
    dry_run: bool
    atoms: list[dict[str, Any]]
    actions: list[BrainSeedAction]

    @property
    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for action in self.actions:
            key = f"{action.system}.{action.verb}"
            counts[key] = counts.get(key, 0) + 1
        return {
            "industry": self.industry,
            "org_id": self.org_id,
            "atom_count": len(self.atoms),
            "action_count": len(self.actions),
            "reset": self.reset,
            "dry_run": self.dry_run,
            "counts": counts,
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "pack_path": self.pack_path,
            "id_prefix": self.id_prefix,
            "atoms": self.atoms,
            "actions": [action.as_dict() for action in self.actions],
        }

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), indent=2, sort_keys=True, default=str)


def seed_industry_brain(
    industry: str,
    org_id: int,
    pack: str | Path | dict[str, Any] | None = None,
    *,
    reset: bool = False,
    dry_run: bool = False,
) -> BrainSeedPlan:
    """Build and optionally execute the Brain seed plan for an industry pack.

    ``pack`` may be omitted, a pack slug, a pack directory path, or a mapping
    containing a ``brain_atoms`` or ``atoms`` list.  The public API returns a
    ``BrainSeedPlan`` in both dry-run and execution mode so orchestrators can log
    exactly what happened.
    """

    industry_slug = _slug(industry)
    org_id = int(org_id)
    pack_path, pack_data = _load_pack_data(industry_slug, pack)
    raw_atoms = _extract_atoms(pack_data, pack_path)
    atoms = [_build_atom(industry_slug, org_id, raw) for raw in raw_atoms]
    actions = _build_actions(industry_slug, org_id, str(pack_path), reset, atoms)
    plan = BrainSeedPlan(
        industry=industry_slug,
        org_id=org_id,
        pack_path=str(pack_path),
        id_prefix=_id_prefix(industry_slug),
        reset=reset,
        dry_run=dry_run,
        atoms=atoms,
        actions=actions,
    )
    if not dry_run:
        execute_plan(plan)
    return plan


def execute_plan(plan: BrainSeedPlan) -> BrainSeedPlan:
    """Execute service-backed actions in ``plan``.

    Neo4j actions are executed directly.  Postgres and Postgres-brain actions are
    intentionally left as hooks because the current ``brain_atoms.yaml`` only
    contains graph atoms; callers can inspect the planned hook actions and wire
    them into a broader orchestrator without import-time side effects.
    """

    neo4j_actions = [a for a in plan.actions if a.system == "neo4j"]
    if neo4j_actions:
        _execute_neo4j(plan, neo4j_actions)
    for action in plan.actions:
        if action.system in {"postgres", "postgres_brain"} and action.status == "planned":
            action.status = "skipped"
            action.message = "execution hook only; no direct write needed for current brain_atoms.yaml"
    return plan


def render_plan_text(plan: BrainSeedPlan) -> str:
    """Render a concise human-readable dry-run/execution summary."""

    lines = [
        "Brain seed plan",
        f"  industry={plan.industry} org_id={plan.org_id} reset={plan.reset} dry_run={plan.dry_run}",
        f"  pack={plan.pack_path}",
        f"  id_prefix={plan.id_prefix}",
        f"  atoms={len(plan.atoms)} actions={len(plan.actions)}",
        "",
    ]
    for action in plan.actions:
        status = f" [{action.status}]" if action.status != "planned" else ""
        lines.append(f"- {action.system}: {action.verb} {action.target}{status}")
        if action.message:
            lines.append(f"  {action.message}")
        if action.params:
            lines.append(f"  params={json.dumps(action.params, sort_keys=True, default=str)}")
    return "\n".join(lines)


def _load_pack_data(industry: str, pack: str | Path | dict[str, Any] | None) -> tuple[Path, dict[str, Any]]:
    if isinstance(pack, dict):
        return Path(f"<in-memory:{industry}>"), pack

    pack_path = _resolve_pack_path(industry, pack)
    if not pack_path.exists():
        raise FileNotFoundError(f"Industry pack not found: {pack_path}")

    data: dict[str, Any] = {}
    org_path = pack_path / "org.yaml"
    if org_path.exists():
        data["org"] = _load_yaml(org_path)
    brain_atoms_path = pack_path / "brain_atoms.yaml"
    if brain_atoms_path.exists():
        data["brain_atoms"] = _load_yaml(brain_atoms_path)
    else:
        data["brain_atoms"] = {"atoms": []}
    return pack_path, data


def _resolve_pack_path(industry: str, pack: str | Path | None) -> Path:
    if pack is None:
        return INDUSTRIES_DIR / industry
    path = Path(pack)
    if path.exists() or path.is_absolute() or "/" in str(pack):
        return path
    return INDUSTRIES_DIR / str(pack)


def _load_yaml(path: Path) -> dict[str, Any]:
    if yaml is None:
        raise RuntimeError("PyYAML is required to read demo industry packs")
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise RuntimeError(f"{path} must contain a YAML mapping")
    return data


def _extract_atoms(pack_data: dict[str, Any], pack_path: Path) -> list[dict[str, Any]]:
    brain_data = pack_data.get("brain_atoms", pack_data)
    atoms = brain_data.get("atoms") if isinstance(brain_data, dict) else None
    if atoms is None:
        return []
    if not isinstance(atoms, list):
        raise RuntimeError(f"{pack_path}/brain_atoms.yaml field 'atoms' must be a list")
    for idx, atom in enumerate(atoms):
        if not isinstance(atom, dict):
            raise RuntimeError(f"brain_atoms.yaml atoms[{idx}] must be a mapping")
        for required in ("id", "type", "title", "summary"):
            if not atom.get(required):
                raise RuntimeError(f"brain_atoms.yaml atoms[{idx}] missing required field: {required}")
    return atoms


def _build_atom(industry: str, org_id: int, raw: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    raw_id = str(raw["id"])
    atom_id = raw_id if raw_id.startswith(_id_prefix(industry)) else f"{_id_prefix(industry)}:{raw_id}"
    related_entities = raw.get("related_entities") or {}
    if not isinstance(related_entities, dict):
        raise RuntimeError(f"related_entities for {raw_id} must be a mapping")

    payload = {
        "title": str(raw["title"]),
        "summary": str(raw["summary"]),
        "industry": industry,
        "demo_raw_id": raw_id,
        "related_entities": related_entities,
    }
    return {
        "id": atom_id,
        "atom_id": atom_id,
        "org_id": org_id,
        "type": str(raw["type"]),
        "label": _label_for_type(str(raw["type"])),
        "schema_version": "demo.brain_seed.v1",
        "source_system": DEMO_SOURCE_SYSTEM,
        "source_run_id": f"demo:{industry}:org:{org_id}",
        "detection_method": "deterministic",
        "confidence": 1.0,
        "event_time": now,
        "ingest_time": now,
        "valid_from": now,
        "payload": payload,
        "related_entities": related_entities,
    }


def _build_actions(
    industry: str,
    org_id: int,
    pack_path: str,
    reset: bool,
    atoms: list[dict[str, Any]],
) -> list[BrainSeedAction]:
    actions: list[BrainSeedAction] = []
    if reset:
        actions.append(
            BrainSeedAction(
                system="neo4j",
                verb="reset",
                target=f"{industry} demo Brain atoms",
                params={"org_id": org_id, "id_prefix": _id_prefix(industry), "pack_path": pack_path},
                statement="MATCH (n:Atom {org_id: $org_id}) WHERE n.id STARTS WITH $id_prefix DETACH DELETE n",
            )
        )
        actions.append(
            BrainSeedAction(
                system="postgres_brain",
                verb="reset_plan",
                target="Brain auxiliary rows",
                params={"org_id": org_id, "id_prefix": _id_prefix(industry)},
                statement="Delete auxiliary rows keyed by demo atom IDs if those tables are enabled.",
            )
        )
    for atom in atoms:
        actions.append(
            BrainSeedAction(
                system="neo4j",
                verb="merge_atom",
                target=atom["id"],
                params={"org_id": org_id, "type": atom["type"], "label": atom["label"], "payload": atom["payload"]},
                statement="MERGE (:Atom:<label> {id: $id, org_id: $org_id}) SET properties from YAML payload",
            )
        )
        for kind, values in sorted((atom.get("related_entities") or {}).items()):
            for value in _coerce_related_values(values):
                ref_id = f"{_id_prefix(industry)}:ref:{_slug(kind)}:{_slug(value)}"
                actions.append(
                    BrainSeedAction(
                        system="neo4j",
                        verb="merge_reference",
                        target=ref_id,
                        params={"org_id": org_id, "kind": kind, "value": value},
                        statement="MERGE (:Atom:DemoReferenceAtom {id: $id, org_id: $org_id})",
                    )
                )
                actions.append(
                    BrainSeedAction(
                        system="neo4j",
                        verb="merge_relation",
                        target=f"{atom['id']} -> {ref_id}",
                        params={"org_id": org_id, "from_id": atom["id"], "to_id": ref_id, "kind": kind},
                        statement="MATCH source/reference atoms and MERGE typed RELATED_TO edge",
                    )
                )
    actions.append(
        BrainSeedAction(
            system="postgres_brain",
            verb="refresh_hook",
            target="embeddings/materialized projections",
            params={"org_id": org_id, "atom_ids": [atom["id"] for atom in atoms]},
            statement="Optional orchestrator hook after graph writes; not required for dry-run.",
        )
    )
    actions.append(
        BrainSeedAction(
            system="postgres",
            verb="audit_hook",
            target="platform demo seed ledger",
            params={"org_id": org_id, "industry": industry, "atom_count": len(atoms)},
            statement="Optional platform audit/outbox hook; existing seed scripts remain backward compatible.",
        )
    )
    return actions


def _execute_neo4j(plan: BrainSeedPlan, actions: list[BrainSeedAction]) -> None:
    try:
        from neo4j import GraphDatabase
    except ImportError as exc:  # pragma: no cover - depends on runtime env
        raise RuntimeError("neo4j driver is required for non-dry-run Brain seeding") from exc

    uri = os.getenv("NEO4J_URI", DEFAULT_NEO4J_URI)
    user = os.getenv("NEO4J_USER", DEFAULT_NEO4J_USER)
    password = os.getenv("NEO4J_PASSWORD") or os.getenv("NEO4J_PASS")
    if not password:
        raise RuntimeError("NEO4J_PASSWORD or NEO4J_PASS is required for non-dry-run Brain seeding")

    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        with driver.session() as session:
            if plan.reset:
                session.run(
                    "MATCH (n:Atom {org_id: $org_id}) WHERE n.id STARTS WITH $id_prefix DETACH DELETE n",
                    org_id=plan.org_id,
                    id_prefix=plan.id_prefix,
                )
                _mark(actions, "reset", status="executed")

            for atom in plan.atoms:
                session.run(_merge_atom_cypher(atom["label"]), row=_neo4j_atom_row(atom, plan))
                _mark(actions, "merge_atom", atom["id"], status="executed")
                for kind, values in sorted((atom.get("related_entities") or {}).items()):
                    for value in _coerce_related_values(values):
                        ref_id = f"{plan.id_prefix}:ref:{_slug(kind)}:{_slug(value)}"
                        session.run(
                            _MERGE_REFERENCE,
                            row={
                                "id": ref_id,
                                "org_id": plan.org_id,
                                "kind": str(kind),
                                "value": str(value),
                                "industry": plan.industry,
                                "source_system": DEMO_SOURCE_SYSTEM,
                                "payload": json.dumps({"kind": kind, "value": value}, sort_keys=True),
                            },
                        )
                        _mark(actions, "merge_reference", ref_id, status="executed")
                        session.run(
                            _merge_relation_cypher(kind),
                            org_id=plan.org_id,
                            from_id=atom["id"],
                            to_id=ref_id,
                            kind=str(kind),
                        )
                        _mark(actions, "merge_relation", f"{atom['id']} -> {ref_id}", status="executed")
    finally:
        driver.close()


def _neo4j_atom_row(atom: dict[str, Any], plan: BrainSeedPlan) -> dict[str, Any]:
    payload = atom["payload"]
    return {
        "id": atom["id"],
        "atom_id": atom["id"],
        "org_id": plan.org_id,
        "type": atom["type"],
        "schema_version": atom["schema_version"],
        "source_system": atom["source_system"],
        "source_run_id": atom["source_run_id"],
        "detection_method": atom["detection_method"],
        "confidence": atom["confidence"],
        "event_time": atom["event_time"],
        "ingest_time": atom["ingest_time"],
        "valid_from": atom["valid_from"],
        "demo_seed": True,
        "demo_industry": plan.industry,
        "title": payload["title"],
        "summary": payload["summary"],
        "payload": json.dumps(payload, sort_keys=True, default=str),
    }


def _merge_atom_cypher(label: str) -> str:
    label = _safe_label(label)
    return f"""
WITH $row AS row
MERGE (n:Atom:{label} {{id: row.id, org_id: row.org_id}})
SET n.atom_id = row.atom_id,
    n.type = row.type,
    n.schema_version = row.schema_version,
    n.source_system = row.source_system,
    n.source_run_id = row.source_run_id,
    n.detection_method = row.detection_method,
    n.confidence = row.confidence,
    n.event_time = datetime(row.event_time),
    n.ingest_time = datetime(row.ingest_time),
    n.valid_from = datetime(row.valid_from),
    n.demo_seed = row.demo_seed,
    n.demo_industry = row.demo_industry,
    n.title = row.title,
    n.summary = row.summary,
    n.payload = row.payload
"""


_MERGE_REFERENCE = """
WITH $row AS row
MERGE (n:Atom:DemoReferenceAtom {id: row.id, org_id: row.org_id})
SET n.atom_id = row.id,
    n.type = 'demo_reference',
    n.kind = row.kind,
    n.value = row.value,
    n.source_system = row.source_system,
    n.demo_seed = true,
    n.demo_industry = row.industry,
    n.payload = row.payload
"""


def _merge_relation_cypher(kind: str) -> str:
    rel_type = f"RELATED_{_slug(kind).upper()}"
    rel_type = _safe_label(rel_type)
    return f"""
MATCH (src:Atom {{id: $from_id, org_id: $org_id}})
MATCH (dst:Atom {{id: $to_id, org_id: $org_id}})
MERGE (src)-[r:{rel_type}]->(dst)
SET r.demo_seed = true,
    r.kind = $kind
"""


def _mark(
    actions: list[BrainSeedAction],
    verb: str,
    target: str | None = None,
    *,
    status: str,
    message: str | None = None,
) -> None:
    for action in actions:
        if action.system != "neo4j" or action.verb != verb:
            continue
        if target is not None and action.target != target:
            continue
        if action.status == "planned":
            action.status = status
            action.message = message
            return


def _coerce_related_values(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    return [str(value)]


def _label_for_type(atom_type: str) -> str:
    return "".join(part.capitalize() for part in _slug(atom_type).split("_")) + "Atom"


def _id_prefix(industry: str) -> str:
    return f"demo:{industry}:brain"


def _slug(value: Any) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", str(value).strip()).strip("_").lower()
    return slug or "unknown"


def _safe_label(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise RuntimeError(f"unsafe Neo4j label/type generated: {value}")
    return value


__all__ = [
    "BrainSeedAction",
    "BrainSeedPlan",
    "INDUSTRIES_DIR",
    "execute_plan",
    "render_plan_text",
    "seed_industry_brain",
]
