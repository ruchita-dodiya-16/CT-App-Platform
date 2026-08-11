from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional, TypedDict

from services.mcp_security.decision_store import append as append_decision
from services.mcp_security.errors import MCPSecurityError

# Plan §5 — every MCP decision must also fork-emit a DecisionAtom AND
# a GovernanceTraceAtom so the recurrence detector and policy
# enforcement loops on the Brain side see the verdict. The bridge
# helpers are no-ops when BRAIN_ENABLED is off, so the import is safe
# even in environments without Brain.
try:  # pragma: no cover — defensive: keep MCP working if brain bridge missing
    from services.brain_bridge import (
        fork_emit_governance_verdict as _brain_emit_verdict,
        fork_emit_raw_ide as _brain_emit_raw_ide,
    )
except Exception:  # pragma: no cover
    def _brain_emit_verdict(*_a, **_kw):  # type: ignore[no-redef]
        return None

    def _brain_emit_raw_ide(*_a, **_kw):  # type: ignore[no-redef]
        return None

_logger = logging.getLogger(__name__)
_WHERE_RE = re.compile(r"^[A-Za-z0-9_./\\-]+:L\d+(?:-L\d+)?$")
_GRAPH_WHERE_RE = re.compile(r"^[A-Za-z0-9_./\\-]+:\d+(?:-\d+)?$")
_CATEGORIES = {
    "broken_object_auth",
    "missing_state_precondition",
    "input_tampering",
    "race_condition",
    "workflow_bypass",
    "ssrf",
    "secrets_in_code",
    "cors_misconfig",
    "csrf_missing",
    "prompt_injection",
    "context_confusion",
    "rate_limit_missing",
    "idempotency_missing",
    "insecure_logging",
    "weak_crypto",
    "client_trusted_calc",
}
_CATEGORY_ALIASES = {
    "authorization": "broken_object_auth",
    "authz": "broken_object_auth",
    "broken_object_level_authorization": "broken_object_auth",
    "bola": "broken_object_auth",
    "idor": "broken_object_auth",
    "insecure_direct_object_reference": "broken_object_auth",
    "sql_injection": "input_tampering",
    "sqli": "input_tampering",
    "xss": "input_tampering",
    "csrf": "csrf_missing",
    "prompt_injection_risk": "prompt_injection",
    "pii_logging": "insecure_logging",
    "sensitive_logging": "insecure_logging",
    "missing_rate_limit": "rate_limit_missing",
    "missing_idempotency": "idempotency_missing",
}

DecisionType = Literal["accepted_risk", "false_positive", "must_fix_later"]


class RecordDecisionResult(TypedDict):
    record_id: str
    stored_at: str


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat()


def _validate_peril(peril: dict) -> None:
    dims = [peril.get(key) for key in ("P", "E", "R", "I", "L")]
    if any(not isinstance(value, int) or value < 0 or value > 3 for value in dims):
        raise MCPSecurityError("invalid peril payload", status_code=400, error_code="MCP_SECURITY_INVALID_DECISION")
    total = peril.get("total")
    if not isinstance(total, int) or total != sum(dims):
        raise MCPSecurityError("invalid peril payload", status_code=400, error_code="MCP_SECURITY_INVALID_DECISION")


def _normalize_category(category: str) -> str:
    normalized = (category or "").strip().lower().replace("-", "_").replace(" ", "_")
    return _CATEGORY_ALIASES.get(normalized, normalized)


def _normalize_where(where: str) -> str:
    normalized = (where or "").strip().replace("\\", "/")
    if _WHERE_RE.fullmatch(normalized):
        return normalized
    if _GRAPH_WHERE_RE.fullmatch(normalized):
        path, line_range = normalized.rsplit(":", 1)
        return f"{path}:L{line_range.replace('-', '-L')}"
    return normalized


def record_decision(
    *,
    user_id: int,
    org_id: Optional[int],
    project_id: Optional[int],
    decision: DecisionType,
    category: str,
    where: str,
    justification: str,
    peril: dict,
) -> RecordDecisionResult:
    _logger.info("mcp_security.decisions.entry org_id=%s project_id=%s user_id=%s", org_id, project_id, user_id)
    started = _utcnow()
    category = _normalize_category(category)
    where = _normalize_where(where)
    if len(justification.encode("utf-8")) > 4 * 1024 or not justification.strip():
        raise MCPSecurityError(
            "invalid decision justification", status_code=400, error_code="MCP_SECURITY_INVALID_DECISION"
        )
    if category not in _CATEGORIES or not _WHERE_RE.fullmatch(where):
        raise MCPSecurityError("invalid decision payload", status_code=400, error_code="MCP_SECURITY_INVALID_DECISION")
    _validate_peril(peril)

    now = _utcnow()
    record_id = str(uuid.uuid4())
    append_decision(
        {
            "record_id": record_id,
            "decision": decision,
            "category": category,
            "where": where,
            "justification": justification,
            "peril": peril,
            "created_at": _iso_utc(now),
            "created_by_user_id": user_id if org_id is not None else 0,
            "project_id": project_id,
        },
        org_id=org_id or 0,
        project_id=project_id,
        zero_config=org_id is None,
    )

    # Plan §5 — fork-emit so the Brain side gets both a DecisionAtom
    # (canonical via ``raw.governance`` with kind=decision) and a
    # GovernanceTraceAtom (kind=verdict). Both helpers are no-ops when
    # BRAIN_GOVERNANCE / BRAIN_ENABLED are off, so this is purely
    # additive on the platform hot path.
    try:
        _brain_emit_verdict(
            {
                "kind": "decision",
                "org_id": org_id or 0,
                "trace_id": record_id,
                "decision_id": record_id,
                "decision": decision,
                "category": category,
                "where": where,
                "justification": justification,
                "peril": peril,
                "actor": user_id,
                "surface": "mcp.record_security_decision",
                "summary": f"{decision} ({category}) at {where}",
                "score": float(peril.get("total") or 0),
                "event_time": _iso_utc(now),
            }
        )
        _brain_emit_verdict(
            {
                "kind": "verdict",
                "org_id": org_id or 0,
                "trace_id": record_id,
                "verdict": decision,
                "policy_id": None,
                "actor": user_id,
                "surface": "mcp.record_security_decision",
                "summary": f"mcp_decision={decision}; category={category}",
                "score": float(peril.get("total") or 0),
                "event_time": _iso_utc(now),
                "extras": {
                    "category": category,
                    "where": where,
                    "peril_total": peril.get("total"),
                },
            }
        )
    except Exception:  # pragma: no cover — best-effort emit
        _logger.debug(
            "mcp_security.decisions.fork_emit_failed",
            exc_info=True,
        )

    latency_ms = int((_utcnow() - started).total_seconds() * 1000)
    _logger.info(
        "mcp_security.decisions.exit org_id=%s project_id=%s latency_ms=%s result_summary=%s",
        org_id,
        project_id,
        latency_ms,
        f"decision={decision}; category={category}",
    )
    return {"record_id": record_id, "stored_at": _iso_utc(now)}
