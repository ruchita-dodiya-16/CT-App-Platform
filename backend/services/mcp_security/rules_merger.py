from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Optional, TypedDict

import yaml
from policy_intelligence.workspace_manager import org_rules_path, project_rules_path

from services.mcp_security.errors import MCPSecurityError


class MergedRules(TypedDict):
    must_use: dict[str, str]
    must_emit: list[str]
    prohibited: list[str]
    required_controls: list[str]


_UNIVERSAL_CONTROLS: tuple[str, ...] = (
    "authn_dependency",
    "per_object_authz",
    "server_side_calculation",
    "state_precondition",
    "secret_externalization",
    "input_bounds",
    # Added to catch Issue 4 gaps: JWT lifetime, audit log integrity, RBAC design
    "short_lived_jwt",
    "audit_log_append_only",
    "dynamic_rbac",
)


_DEFAULTS: MergedRules = {
    "must_use": {},
    "must_emit": [],
    "prohibited": [],
    "required_controls": list(_UNIVERSAL_CONTROLS),
}


def _load_rules_file(path: Path) -> MergedRules:
    if not path.is_file():
        return {"must_use": {}, "must_emit": [], "prohibited": [], "required_controls": []}
    try:
        with path.open("r", encoding="utf-8") as handle:
            raw = yaml.safe_load(handle) or {}
    except yaml.YAMLError as exc:
        raise MCPSecurityError("Failed to parse rules YAML", details={"path": str(path)}) from exc
    if not isinstance(raw, dict):
        return {"must_use": {}, "must_emit": [], "prohibited": [], "required_controls": []}
    return {
        "must_use": {str(key): str(value) for key, value in (raw.get("must_use") or {}).items()}
        if isinstance(raw.get("must_use"), dict)
        else {},
        "must_emit": [str(item) for item in raw.get("must_emit", []) if str(item).strip()]
        if isinstance(raw.get("must_emit"), list)
        else [],
        "prohibited": [str(item) for item in raw.get("prohibited", []) if str(item).strip()]
        if isinstance(raw.get("prohibited"), list)
        else [],
        "required_controls": [str(item) for item in raw.get("required_controls", []) if str(item).strip()]
        if isinstance(raw.get("required_controls"), list)
        else [],
    }


def _merge_pair(base: MergedRules, override: MergedRules) -> MergedRules:
    must_use = dict(base["must_use"])
    must_use.update(override["must_use"])
    return {
        "must_use": must_use,
        "must_emit": list(dict.fromkeys([*base["must_emit"], *override["must_emit"]])),
        "prohibited": list(dict.fromkeys([*base["prohibited"], *override["prohibited"]])),
        "required_controls": list(dict.fromkeys([*base["required_controls"], *override["required_controls"]])),
    }


def merge(*, org_id: Optional[int], project_id: Optional[int]) -> MergedRules:
    merged = deepcopy(_DEFAULTS)
    if org_id is None:
        return merged
    merged = _merge_pair(merged, _load_rules_file(org_rules_path(str(org_id))))
    if project_id is not None:
        merged = _merge_pair(merged, _load_rules_file(project_rules_path(str(org_id), str(project_id))))
    return merged
