"""Factories for synthetic atoms / edges / webhook payloads."""

from __future__ import annotations

import time
import uuid
from typing import Any


def _ulid() -> str:
    return uuid.uuid4().hex[:26]


def sample_secure_intent(*, org_id: int = 1) -> dict[str, Any]:
    return {
        "type": "secure_intent",
        "org_id": org_id,
        "agent": {"kind": "cursor", "version": "claude-4.6"},
        "task": "Add CSRF protection to /reset-password endpoint",
        "files_touched": ["backend/api/v1/routes/auth.py"],
        "event_time": int(time.time() * 1000),
    }


def sample_pr_open(
    *, org_id: int = 1, pr_id: str = "demo-org/demo-repo#42"
) -> dict[str, Any]:
    return {
        "type": "pull_request",
        "action": "opened",
        "org_id": org_id,
        "pr_id": pr_id,
        "branch": "chg_8a2f/csrf-fix",
        "files": ["backend/api/v1/routes/auth.py"],
        "author": "alice",
        "body": "<!-- change-id: chg_8a2f --> Add CSRF token verification.",
        "event_time": int(time.time() * 1000),
    }


def sample_change_atom(
    *, org_id: int = 1, change_id: str = "chg_8a2f"
) -> dict[str, Any]:
    return {
        "id": change_id,
        "org_id": org_id,
        "type": "change",
        "schema_version": "1",
        "event_time": int(time.time() * 1000),
        "change_id": change_id,
        "change_id_confidence": 1.0,
        "source_system": "secure_intent",
        "detection_method": "minted",
        "confidence": 1.0,
        "payload": {
            "title": "Add CSRF protection to /reset-password",
            "intent_id": f"intent:secure_intent_{change_id[-4:]}",
            "primary_owner": "alice",
            "status": "in_review",
            "readiness_score": 0.72,
            "readiness_band": "amber",
            "components": {
                "plan_check_pass_rate": 0.9,
                "risk_score": 0.4,
                "human_review_coverage": 0.5,
                "precedent_safety": 0.85,
            },
            "denormalized_counts": {
                "decisions": 1,
                "reviews": 0,
                "risks": 1,
                "verifications": 0,
            },
        },
    }


def sample_feedback_atom(
    *, target_atom_id: str, verdict: str = "correct"
) -> dict[str, Any]:
    return {
        "id": _ulid(),
        "org_id": 1,
        "type": "feedback",
        "schema_version": "1",
        "event_time": int(time.time() * 1000),
        "source_system": "ide",
        "detection_method": "user_feedback",
        "confidence": 0.95,
        "payload": {
            "target_atom_id": target_atom_id,
            "verdict": verdict,
            "predicted_confidence": 0.85,
            "observed_correctness": 1.0 if verdict == "correct" else 0.0,
        },
    }
