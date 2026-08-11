from __future__ import annotations

import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, Optional, TypedDict

import yaml
from policy_intelligence.workspace_manager import ensure_org_workspace, ensure_project_workspace

from services.mcp_security._io import atomic_write_text
from services.mcp_security.errors import MCPSecurityError

_BUILTIN_LIST = list


def _resolved_path_is_under(path: Path, root: Path) -> bool:
    """True iff path.resolve() lies at or under root.resolve() (Windows-safe)."""

    def _norm(p: Path) -> str:
        s = os.path.normcase(str(p.resolve()))
        if s.startswith("\\\\?\\"):
            s = s[4:]
        return s

    try:
        rp = _norm(path)
        rr = _norm(root)
    except OSError:
        return False
    if rp == rr:
        return True
    prefix = f"{rr}{os.sep}"
    return rp.startswith(prefix)


DecisionType = Literal["accepted_risk", "false_positive", "must_fix_later"]


PerilScore = TypedDict(
    "PerilScore",
    {
        "P": int,
        "E": int,
        "R": int,
        "I": int,
        "L": int,
        "total": int,
    },
)


class DecisionRecord(TypedDict):
    record_id: str
    decision: DecisionType
    category: str
    where: str
    justification: str
    peril: PerilScore
    created_at: str
    created_by_user_id: int
    project_id: Optional[int]


def _path_for(*, org_id: int, project_id: Optional[int], zero_config: bool) -> Path:
    if zero_config:
        root = (Path.cwd() / ".cognitivtrust").resolve()
        path = (Path.cwd() / ".cognitivtrust" / "decisions.yml").resolve()
    elif project_id is not None:
        base = ensure_project_workspace(str(org_id), str(project_id))
        root = base.resolve()
        path = (base / ".mcp_security_decisions" / "decisions.yml").resolve()
    else:
        base = ensure_org_workspace(str(org_id))
        root = base.resolve()
        path = (base / ".mcp_security_decisions" / "decisions.yml").resolve()
    if not _resolved_path_is_under(path, root):
        raise MCPSecurityError(
            "Decision store path outside workspace",
            error_code="MCP_SECURITY_DECISION_PATH_INVALID",
            status_code=500,
        )
    return path


def _read_doc(path: Path) -> dict:
    if not path.is_file():
        return {"version": 1, "decisions": []}
    with path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    if not isinstance(raw, dict):
        return {"version": 1, "decisions": []}
    decisions = raw.get("decisions")
    return {"version": 1, "decisions": decisions if isinstance(decisions, _BUILTIN_LIST) else []}


def _write_doc(path: Path, data: dict) -> None:
    atomic_write_text(
        path,
        yaml.safe_dump(data, default_flow_style=False, allow_unicode=False, sort_keys=False),
    )


@contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_suffix(path.suffix + ".lock")
    with lock_path.open("a+", encoding="utf-8") as handle:
        start = time.monotonic()
        acquired = False
        while time.monotonic() - start < 5.0:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    handle.write("0")
                    handle.flush()
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError:
                time.sleep(0.05)
        if not acquired:
            raise MCPSecurityError(
                "decision_store_lock_timeout",
                error_code="MCP_SECURITY_DECISION_LOCK_TIMEOUT",
                status_code=503,
            )
        try:
            yield
        finally:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass


def append(
    record: DecisionRecord,
    *,
    org_id: int,
    project_id: Optional[int],
    zero_config: bool = False,
) -> Path:
    path = _path_for(org_id=org_id, project_id=project_id, zero_config=zero_config)
    with _locked(path):
        document = _read_doc(path)
        existing: list[dict] = document["decisions"]
        if any(item.get("record_id") == record["record_id"] for item in existing):
            return path
        deduped = [
            item
            for item in existing
            if (item.get("where"), item.get("category")) != (record["where"], record["category"])
        ]
        deduped.append(record)
        _write_doc(path, {"version": 1, "decisions": deduped})
    return path


def list(*, org_id: int, project_id: Optional[int], zero_config: bool = False) -> list[DecisionRecord]:
    path = _path_for(org_id=org_id, project_id=project_id, zero_config=zero_config)
    with _locked(path):
        return _read_doc(path)["decisions"]


def suppression_mask(
    *,
    org_id: int,
    project_id: Optional[int],
    zero_config: bool = False,
) -> set[tuple[str, str]]:
    return {
        (record["where"], record["category"])
        for record in list(org_id=org_id, project_id=project_id, zero_config=zero_config)
        if record.get("decision") in {"accepted_risk", "false_positive"}
    }
