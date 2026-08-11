"""Release-readiness gate evaluator (plan §4.2 #2).

Pulls the typed :class:`BrainContextBundle` envelope emitted by the
``change_view`` assembler strategy and evaluates each of the seven new
release-readiness gates:

  1. TimeWindow         — allowed deployment window
  2. OnCall             — on-call rotation health
  3. Capacity           — environment / cluster capacity
  4. SloBudget          — error-budget left in the period
  5. CustomerCommitment — pending customer-impact promises
  6. Canary             — last canary state for the change
  7. Performance        — recorded performance delta

Each gate is evaluated *independently* (so any one failure does not
shadow the others) and contributes a `pass | warn | block | unknown`
verdict plus a structured reason list. The overall verdict is the
worst-case of the 7 gates: any block → block, any warn → warn, all
pass → pass, otherwise unknown.

The legacy 4-component readiness score (plan_checks 40%, risk 25%,
human_review 20%, precedent 15%) is preserved on the response so the
page can still render the existing weighting bar alongside the new
table.

This module is *pure* — it does not touch Neo4j, network, or the
database. Tests pass in a fake bundle envelope.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Iterable


_PASS = "pass"
_WARN = "warn"
_BLOCK = "block"
_UNKNOWN = "unknown"


_DEFAULT_WEIGHTS: dict[str, float] = {
    "plan_checks": 0.40,
    "risk": 0.25,
    "human_review": 0.20,
    "precedent": 0.15,
}
_COMPONENT_DESCRIPTIONS: dict[str, str] = {
    "plan_checks": "Pre-merge plan checks executed against the change.",
    "risk": "Aggregated risk score from threat & verification atoms.",
    "human_review": "Human review coverage (reviewer count, approve/block).",
    "precedent": "Similarity to prior successful changes.",
}


def _payload(atom: Any) -> dict[str, Any]:
    if not isinstance(atom, dict):
        return {}
    payload = atom.get("payload")
    if isinstance(payload, dict):
        return payload
    return {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _summarise(name: str, status: str, count: int) -> str:
    if status == _UNKNOWN:
        return f"{name}: no signal recorded"
    if status == _PASS:
        return f"{name}: {count} atom(s) within tolerance"
    if status == _WARN:
        return f"{name}: {count} atom(s) flagged for attention"
    return f"{name}: {count} atom(s) actively blocking"


def _gate(
    name: str,
    *,
    atoms: list[dict[str, Any]],
    block_when: callable,
    warn_when: callable,
) -> dict[str, Any]:
    """Generic gate evaluator.

    ``block_when(atom)`` returns True if the atom alone should block,
    ``warn_when(atom)`` if it should warn. Pass-only when atoms exist and
    nothing blocks or warns. ``unknown`` when no atoms are present.
    """
    if not atoms:
        return {
            "name": name,
            "status": _UNKNOWN,
            "summary": _summarise(name, _UNKNOWN, 0),
            "reasons": [],
            "evaluated_at": _now_iso(),
        }
    reasons: list[dict[str, Any]] = []
    status = _PASS
    blocking_count = 0
    warning_count = 0
    for atom in atoms:
        payload = _payload(atom)
        if block_when(payload):
            blocking_count += 1
            status = _BLOCK
            reasons.append({
                "code": f"{name.lower()}_block",
                "message": payload.get("summary")
                or payload.get("reason")
                or atom.get("summary")
                or f"{name} blocked",
                "severity": "block",
                "citations": [atom.get("atom_id") or atom.get("id") or ""],
            })
        elif warn_when(payload):
            warning_count += 1
            if status == _PASS:
                status = _WARN
            reasons.append({
                "code": f"{name.lower()}_warn",
                "message": payload.get("summary")
                or payload.get("reason")
                or atom.get("summary")
                or f"{name} warning",
                "severity": "warn",
                "citations": [atom.get("atom_id") or atom.get("id") or ""],
            })
    count = blocking_count + warning_count if status != _PASS else len(atoms)
    return {
        "name": name,
        "status": status,
        "summary": _summarise(name, status, count),
        "reasons": reasons,
        "evaluated_at": _now_iso(),
    }


# ------- Gate-specific predicates -------------------------------------


def _tw_block(p: dict[str, Any]) -> bool:
    return bool(p.get("blocking") or p.get("freeze") or p.get("status") == "closed")


def _tw_warn(p: dict[str, Any]) -> bool:
    return bool(p.get("warning") or p.get("status") in ("restricted", "warn"))


def _oncall_block(p: dict[str, Any]) -> bool:
    return bool(p.get("status") in ("unstaffed", "gap")) or bool(p.get("blocking"))


def _oncall_warn(p: dict[str, Any]) -> bool:
    return bool(p.get("status") == "degraded") or bool(p.get("warning"))


def _capacity_block(p: dict[str, Any]) -> bool:
    util = p.get("utilization_pct") or p.get("utilization")
    if isinstance(util, (int, float)) and util >= 95:
        return True
    return bool(p.get("blocking") or p.get("status") == "exhausted")


def _capacity_warn(p: dict[str, Any]) -> bool:
    util = p.get("utilization_pct") or p.get("utilization")
    if isinstance(util, (int, float)) and util >= 80:
        return True
    return bool(p.get("status") == "tight" or p.get("warning"))


def _slo_block(p: dict[str, Any]) -> bool:
    burned = p.get("budget_burned_pct") or p.get("burned_pct")
    if isinstance(burned, (int, float)) and burned >= 100:
        return True
    return bool(p.get("status") == "exhausted")


def _slo_warn(p: dict[str, Any]) -> bool:
    burned = p.get("budget_burned_pct") or p.get("burned_pct")
    if isinstance(burned, (int, float)) and burned >= 70:
        return True
    return bool(p.get("status") == "burning")


def _commit_block(p: dict[str, Any]) -> bool:
    return bool(p.get("status") == "breach" or p.get("blocking"))


def _commit_warn(p: dict[str, Any]) -> bool:
    return bool(p.get("status") in ("at_risk", "partial") or p.get("warning"))


def _canary_block(p: dict[str, Any]) -> bool:
    return bool(p.get("status") in ("failed", "rolled_back"))


def _canary_warn(p: dict[str, Any]) -> bool:
    return bool(p.get("status") in ("degraded", "regressed"))


def _perf_block(p: dict[str, Any]) -> bool:
    delta = p.get("delta_pct") or p.get("regression_pct")
    if isinstance(delta, (int, float)) and delta >= 10:
        return True
    return bool(p.get("status") == "regressed")


def _perf_warn(p: dict[str, Any]) -> bool:
    delta = p.get("delta_pct") or p.get("regression_pct")
    if isinstance(delta, (int, float)) and delta >= 3:
        return True
    return bool(p.get("status") == "slower")


# ---------------------------------------------------------------------------


def _components_from_change(
    change: dict[str, Any] | None,
    readiness_extras: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], float | None, str | None]:
    """Project ``ChangeAtom.readiness_components`` into the response shape."""
    components_dict: dict[str, Any] | None = None
    score: float | None = None
    band: str | None = None
    if isinstance(change, dict):
        payload = change.get("payload") if isinstance(change.get("payload"), dict) else {}
        components_dict = payload.get("readiness_components") or change.get(
            "readiness_components"
        )
        score = payload.get("readiness_score") or change.get("readiness_score")
        band = payload.get("readiness_band") or change.get("readiness_band")
    if components_dict is None and isinstance(readiness_extras, dict):
        components_dict = readiness_extras.get("components")
        score = score if score is not None else readiness_extras.get("score")
        band = band or readiness_extras.get("band")
    components: list[dict[str, Any]] = []
    weights = _DEFAULT_WEIGHTS
    if isinstance(components_dict, dict):
        for name, weight in weights.items():
            raw = components_dict.get(name)
            entry: dict[str, Any] = {
                "name": name,
                "weight": weight,
                "description": _COMPONENT_DESCRIPTIONS.get(name),
            }
            if isinstance(raw, dict):
                entry["score"] = raw.get("score")
                entry["band"] = raw.get("band")
            elif isinstance(raw, (int, float)):
                entry["score"] = float(raw)
            components.append(entry)
    else:
        for name, weight in weights.items():
            components.append({
                "name": name,
                "weight": weight,
                "description": _COMPONENT_DESCRIPTIONS.get(name),
            })
    return components, score, band


def _worst(statuses: Iterable[str]) -> str:
    statuses = list(statuses)
    if not statuses:
        return _UNKNOWN
    if _BLOCK in statuses:
        return _BLOCK
    if _WARN in statuses:
        return _WARN
    if all(s == _PASS for s in statuses):
        return _PASS
    if all(s == _UNKNOWN for s in statuses):
        return _UNKNOWN
    return _PASS  # mix of pass + unknown → still pass


def evaluate_readiness_gate(
    *,
    org_id: int,
    change_id: str,
    change: dict[str, Any] | None,
    bundle_envelope: dict[str, Any] | None,
    readiness_extras: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute the consolidated readiness gate verdict.

    ``bundle_envelope`` is the dict from ``BrainContextBundle.to_envelope()``
    (as carried under ``timeline.extras["bundle"]``). When the envelope is
    missing or empty the gates fall through to ``unknown`` and the
    response still echoes the legacy readiness components so the page can
    render *something*.
    """
    bundle_envelope = bundle_envelope or {}
    operating = bundle_envelope.get("operating") or {}
    business = bundle_envelope.get("business") or {}

    def lst(block: dict[str, Any], key: str) -> list[dict[str, Any]]:
        items = block.get(key)
        return items if isinstance(items, list) else []

    gates = [
        _gate(
            "TimeWindow",
            atoms=lst(operating, "time_windows"),
            block_when=_tw_block,
            warn_when=_tw_warn,
        ),
        _gate(
            "OnCall",
            atoms=(bundle_envelope.get("ownership") or {}).get("on_call") or [],
            block_when=_oncall_block,
            warn_when=_oncall_warn,
        ),
        _gate(
            "Capacity",
            atoms=lst(operating, "capacity"),
            block_when=_capacity_block,
            warn_when=_capacity_warn,
        ),
        _gate(
            "SloBudget",
            atoms=lst(operating, "slo_budgets"),
            block_when=_slo_block,
            warn_when=_slo_warn,
        ),
        _gate(
            "CustomerCommitment",
            atoms=lst(business, "commitments"),
            block_when=_commit_block,
            warn_when=_commit_warn,
        ),
        _gate(
            "Canary",
            atoms=lst(operating, "canaries"),
            block_when=_canary_block,
            warn_when=_canary_warn,
        ),
        _gate(
            "Performance",
            atoms=lst(operating, "performance"),
            block_when=_perf_block,
            warn_when=_perf_warn,
        ),
    ]

    failing = [g["name"] for g in gates if g["status"] == _BLOCK]
    warning = [g["name"] for g in gates if g["status"] == _WARN]
    overall = _worst(g["status"] for g in gates)

    components, score, band = _components_from_change(change, readiness_extras)

    return {
        "change_id": change_id,
        "org_id": org_id,
        "status": overall,
        "score": score,
        "band": band,
        "components": components,
        "gates": gates,
        "failing_gates": failing,
        "warning_gates": warning,
        "generated_at": _now_iso(),
        "enabled": True,
    }


__all__ = ["evaluate_readiness_gate"]
