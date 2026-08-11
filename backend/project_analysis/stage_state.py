"""
Stage state helpers for resume-safe project analysis execution.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from project_analysis.constants import PROJECT_ANALYSIS_STAGES


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_stage_state() -> Dict[str, Any]:
    return {
        "current_stage": None,
        "stages": {
            stage: {
                "status": "pending",
                "attempt_count": 0,
                "started_at": None,
                "completed_at": None,
                "error_code": None,
                "error_message": None,
                "artifact_key": None,
                "input_fingerprint": None,
            }
            for stage in PROJECT_ANALYSIS_STAGES
        },
        "updated_at": _utc_now_iso(),
    }


def mark_stage_running(state: Dict[str, Any], stage: str) -> Dict[str, Any]:
    stage_item = state["stages"][stage]
    stage_item["status"] = "running"
    stage_item["attempt_count"] = int(stage_item.get("attempt_count") or 0) + 1
    stage_item["started_at"] = _utc_now_iso()
    stage_item["error_code"] = None
    stage_item["error_message"] = None
    state["current_stage"] = stage
    state["updated_at"] = _utc_now_iso()
    return state


def mark_stage_completed(
    state: Dict[str, Any],
    stage: str,
    artifact_key: str | None = None,
    input_fingerprint: str | None = None,
) -> Dict[str, Any]:
    stage_item = state["stages"][stage]
    stage_item["status"] = "completed"
    stage_item["completed_at"] = _utc_now_iso()
    if artifact_key is not None:
        stage_item["artifact_key"] = artifact_key
    if input_fingerprint is not None:
        stage_item["input_fingerprint"] = input_fingerprint
    state["updated_at"] = _utc_now_iso()
    return state


def mark_stage_failed(
    state: Dict[str, Any],
    stage: str,
    error_code: str,
    error_message: str,
) -> Dict[str, Any]:
    stage_item = state["stages"][stage]
    stage_item["status"] = "failed"
    stage_item["completed_at"] = _utc_now_iso()
    stage_item["error_code"] = error_code
    stage_item["error_message"] = error_message
    state["current_stage"] = stage
    state["updated_at"] = _utc_now_iso()
    return state


def mark_stage_partial(
    state: Dict[str, Any],
    stage: str,
    error_message: str,
) -> Dict[str, Any]:
    stage_item = state["stages"][stage]
    stage_item["status"] = "partial_completed"
    stage_item["completed_at"] = _utc_now_iso()
    stage_item["error_message"] = error_message
    state["current_stage"] = stage
    state["updated_at"] = _utc_now_iso()
    return state


def get_last_failed_stage(state: Dict[str, Any]) -> str | None:
    for stage in PROJECT_ANALYSIS_STAGES:
        if state["stages"].get(stage, {}).get("status") == "failed":
            return stage
    return None
