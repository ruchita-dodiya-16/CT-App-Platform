from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import Literal, Sequence

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from services.mcp_security.errors import KnowledgeLoadError

StrideAILetter = Literal["S", "T", "R", "I", "D", "E", "PI", "MP", "CC", "HV"]
NonStrideConcern = Literal["crud", "auth", "file_io", "external_call", "llm_agent", "microservices"]
ControlId = str
FrameworkHint = Literal["default", "fastapi", "express", "flask", "django", "nestjs", "spring"]

_HERE = Path(__file__).resolve().parent
_LOCK = Lock()
_CACHE: "KnowledgeCache | None" = None


class _FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class QuestionPack(_FrozenModel):
    questions: list[str]
    required_controls: list[ControlId]
    keywords: list[str]


class SuggestedPattern(_FrozenModel):
    by_framework: dict[FrameworkHint, str]


class RequiredControl(_FrozenModel):
    name: str
    description: str
    intent: str
    enforcement_expectations: list[str] = []
    acceptable_implementations: list[str] = []
    anti_patterns: list[str] = []
    suggested_pattern: SuggestedPattern
    must_be_present_in: list[Literal["plan", "diff"]]


class TriageGate(_FrozenModel):
    id: str
    question: str
    on_yes: str
    on_no: str
    leaf: bool = False


class TriageLeaf(_FrozenModel):
    kind: Literal["tp", "fp", "ar"]
    description: str


class PerilLevel(_FrozenModel):
    definition: str


class PerilDimension(_FrozenModel):
    description: str
    levels: dict[Literal[0, 1, 2, 3], PerilLevel]


class PerilConfig(_FrozenModel):
    version: Literal[1]
    dimensions: dict[Literal["P", "E", "R", "I", "L"], PerilDimension]
    category_modifiers: dict[str, dict[Literal["P", "E", "R", "I", "L"], int]]
    context_boosts: dict[Literal["production_critical"], dict[Literal["P", "E", "R", "I", "L"], int]]
    thresholds: dict[Literal["block", "warn"], int]
    max_total: int


class FPRule(_FrozenModel):
    id: str
    when: dict
    drop: bool
    reason: str


class E8Entry(_FrozenModel):
    check_id: str
    domain: str
    category: str
    description: str
    risk_level: Literal["Critical", "High", "Medium", "Low"]
    control_ids: list[ControlId]
    stride_ai_letters: list[StrideAILetter]


class _VersionedModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]


class _QuestionPacksFile(_VersionedModel):
    letters: dict[StrideAILetter, QuestionPack]
    concerns: dict[NonStrideConcern, QuestionPack]


class _RequiredControlsFile(_VersionedModel):
    controls: dict[ControlId, RequiredControl]


class _TriageTreeFile(_VersionedModel):
    gates: list[TriageGate]
    leaves: dict[str, TriageLeaf]


class _FPRulesFile(_VersionedModel):
    rules: list[FPRule]


class _E8ChecklistFile(_VersionedModel):
    entries: list[E8Entry]


class KnowledgeCache(_FrozenModel):
    question_packs: dict[str, QuestionPack]
    required_controls: dict[ControlId, RequiredControl]
    triage_gates: dict[str, TriageGate]
    peril_config: PerilConfig
    fp_rules: list[FPRule]
    e8_entries: list[E8Entry]


def _load_yaml(name: str) -> object:
    path = _HERE / name
    try:
        with path.open("r", encoding="utf-8") as handle:
            return yaml.safe_load(handle)
    except FileNotFoundError as exc:
        raise KnowledgeLoadError(f"Missing knowledge file: {name}") from exc
    except yaml.YAMLError as exc:
        raise KnowledgeLoadError(f"Failed to parse knowledge file: {name}", details={"path": str(path)}) from exc


def _validate_refs(
    question_packs: _QuestionPacksFile, controls: _RequiredControlsFile, triage: _TriageTreeFile, e8: _E8ChecklistFile
) -> None:
    control_ids = set(controls.controls.keys())
    for packs in (question_packs.letters, question_packs.concerns):
        for pack in packs.values():
            missing = [control_id for control_id in pack.required_controls if control_id not in control_ids]
            if missing:
                raise KnowledgeLoadError("Question pack references unknown control_id", details={"missing": missing})
    valid_targets = {gate.id for gate in triage.gates} | set(triage.leaves.keys())
    for gate in triage.gates:
        if gate.on_yes not in valid_targets or gate.on_no not in valid_targets:
            raise KnowledgeLoadError(
                "triage_tree.yaml contains an invalid transition target", details={"gate_id": gate.id}
            )
    for entry in e8.entries:
        missing = [control_id for control_id in entry.control_ids if control_id not in control_ids]
        if missing:
            raise KnowledgeLoadError(
                "E.8 entry references unknown control_id", details={"check_id": entry.check_id, "missing": missing}
            )


def _build_cache() -> KnowledgeCache:
    try:
        question_packs = _QuestionPacksFile.model_validate(_load_yaml("stride_ai_question_packs.yaml"))
        required_controls = _RequiredControlsFile.model_validate(_load_yaml("required_controls.yaml"))
        triage_tree = _TriageTreeFile.model_validate(_load_yaml("triage_tree.yaml"))
        peril_config = PerilConfig.model_validate(_load_yaml("peril_scoring.yaml"))
        fp_rules = _FPRulesFile.model_validate(_load_yaml("fp_suppression_rules.yaml"))
        e8_file = _E8ChecklistFile.model_validate(_load_yaml("e8_checklist.yaml"))
    except ValidationError as exc:
        raise KnowledgeLoadError("Knowledge schema validation failed", details=exc.errors()) from exc
    _validate_refs(question_packs, required_controls, triage_tree, e8_file)
    return KnowledgeCache(
        question_packs={**question_packs.letters, **question_packs.concerns},
        required_controls=required_controls.controls,
        triage_gates={gate.id: gate for gate in triage_tree.gates},
        peril_config=peril_config,
        fp_rules=fp_rules.rules,
        e8_entries=e8_file.entries,
    )


def _ensure_cache() -> KnowledgeCache:
    global _CACHE
    if _CACHE is None:
        with _LOCK:
            if _CACHE is None:
                _CACHE = _build_cache()
    return _CACHE


def get_question_pack(letter_or_concern: str) -> QuestionPack:
    cache = _ensure_cache()
    try:
        return cache.question_packs[letter_or_concern]
    except KeyError as exc:
        raise KnowledgeLoadError(
            "Unknown question pack requested", details={"letter_or_concern": letter_or_concern}
        ) from exc


def get_required_controls(ids: Sequence[ControlId]) -> dict[ControlId, RequiredControl]:
    controls = _ensure_cache().required_controls
    return {control_id: controls[control_id] for control_id in ids if control_id in controls}


def get_all_required_controls() -> dict[ControlId, RequiredControl]:
    return dict(_ensure_cache().required_controls)


def get_triage_tree() -> dict[str, TriageGate]:
    return dict(_ensure_cache().triage_gates)


def get_peril_config() -> PerilConfig:
    return _ensure_cache().peril_config


def get_fp_rules() -> list[FPRule]:
    return list(_ensure_cache().fp_rules)


def get_e8_for(
    *,
    control_ids: Sequence[ControlId] | None = None,
    letters: Sequence[StrideAILetter] | None = None,
) -> list[E8Entry]:
    wanted_controls = set(control_ids or [])
    wanted_letters = set(letters or [])
    results: list[E8Entry] = []
    for entry in _ensure_cache().e8_entries:
        control_match = not wanted_controls or bool(wanted_controls.intersection(entry.control_ids))
        letter_match = not wanted_letters or bool(wanted_letters.intersection(entry.stride_ai_letters))
        if control_match and letter_match:
            results.append(entry)
    return results


def reload_knowledge() -> None:
    global _CACHE
    with _LOCK:
        _CACHE = None
