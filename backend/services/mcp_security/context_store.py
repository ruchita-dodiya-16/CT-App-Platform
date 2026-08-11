from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, TypedDict

from policy_intelligence.workspace_manager import ensure_org_workspace

from services.mcp_security._io import atomic_write_text
from services.mcp_security.errors import ContextNotFoundError, CrossTenantAccessError, MCPSecurityError

_UUID4_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class ContextRecord(TypedDict, total=False):
    """On-disk context record produced by ``run_secure_intent``.

    ``total=False`` so the new ``brain_context`` field can be added without
    forcing every existing call site / test to materialise it; the original
    record fields are still always written by the intent service.
    """

    context_id: str
    org_id: int
    project_id: Optional[int]
    created_at: str
    expires_at: str
    task_types: list[str]
    stride_ai_letters: list[str]
    required_controls: list[str]
    project_rules: dict
    defaults: dict
    repo_signals: dict
    architecture_summary: dict
    prior_decisions: list[dict]
    brain_context: dict[str, Any]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _base_dir(*, org_id: int, zero_config: bool) -> Path:
    if zero_config:
        return Path.cwd() / ".cognitivtrust" / "contexts"
    return ensure_org_workspace(str(org_id)) / ".mcp_security_contexts"


def _validate_context_id(context_id: str) -> None:
    if not _UUID4_RE.fullmatch(context_id):
        raise ContextNotFoundError(context_id)


def _norm_resolved_path_str(path: Path) -> str:
    s = os.path.normcase(str(path.resolve()))
    if s.startswith("\\\\?\\"):
        s = s[4:]
    return s


def _resolved_under_workspace(path: Path, root: Path) -> bool:
    """Windows-safe: normalize ``\\\\?\\`` long paths before prefix compare."""
    try:
        pn = _norm_resolved_path_str(path)
        rn = _norm_resolved_path_str(root)
    except OSError:
        return False
    return pn == rn or pn.startswith(f"{rn}{os.sep}")


def _path_for(context_id: str, *, org_id: int, zero_config: bool) -> Path:
    _validate_context_id(context_id)
    parent = _base_dir(org_id=org_id, zero_config=zero_config)
    parent.mkdir(parents=True, exist_ok=True)
    resolved_parent = parent.resolve()
    if zero_config:
        workspace_root = (Path.cwd() / ".cognitivtrust").resolve()
    else:
        workspace_root = ensure_org_workspace(str(org_id)).resolve()
    if not _resolved_under_workspace(resolved_parent, workspace_root):
        raise ContextNotFoundError(context_id)
    path = (parent / f"{context_id}.json").resolve()
    if not _resolved_under_workspace(path, workspace_root):
        raise ContextNotFoundError(context_id)
    if _norm_resolved_path_str(path.parent) != _norm_resolved_path_str(resolved_parent):
        raise ContextNotFoundError(context_id)
    return path


def put(record: ContextRecord, *, zero_config: bool = False) -> Path:
    path = _path_for(record["context_id"], org_id=record["org_id"], zero_config=zero_config)
    try:
        atomic_write_text(
            path,
            json.dumps(record, ensure_ascii=True, sort_keys=True),
            mode=0o600,
        )
        return path
    except OSError as exc:
        raise MCPSecurityError(
            "Failed to write context record",
            error_code="MCP_SECURITY_CONTEXT_WRITE_FAILED",
            status_code=500,
            details={"context_id": record["context_id"]},
        ) from exc


def get(context_id: str, *, org_id: int, zero_config: bool = False) -> ContextRecord:
    path = _path_for(context_id, org_id=org_id, zero_config=zero_config)
    try:
        with path.open("r", encoding="utf-8") as handle:
            record = json.load(handle)
    except FileNotFoundError as exc:
        raise ContextNotFoundError(context_id) from exc
    except OSError as exc:
        raise ContextNotFoundError(context_id) from exc

    if int(record.get("org_id", 0)) not in (0, org_id):
        raise CrossTenantAccessError(context_id)

    try:
        raw_expires = str(record["expires_at"])
        if raw_expires.endswith("Z"):
            raw_expires = raw_expires[:-1] + "+00:00"
        expires_at = datetime.fromisoformat(raw_expires)
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
    except (KeyError, ValueError, TypeError) as exc:
        raise ContextNotFoundError(context_id) from exc
    if _utcnow() > expires_at:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise ContextNotFoundError(context_id)

    return record


def delete(context_id: str, *, org_id: int, zero_config: bool = False) -> None:
    path = _path_for(context_id, org_id=org_id, zero_config=zero_config)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
