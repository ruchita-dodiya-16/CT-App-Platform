"""``POST /v1/brain/ask`` — universal Q&A surface (plan §4.7).

Single endpoint that any client (IDE, PR comment, Slack, Compliance
dashboard, internal CLI) can hit to ask the Brain a free-text
question and receive a sourced, audit-stamped answer.

The route is a thin transport around
:func:`services.brain_bridge.ask_brain`: validation + flag gate +
RBAC + soft rate limiting. The intent routing and fusion strategy
dispatch live in the bridge so MCP / Slack call sites can share the
exact same code path.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from api.v1.schemas.brain_ask import (
    BrainAskCitation,
    BrainAskRequest,
    BrainAskResponse,
)
from services.rbac import get_current_user, require_org_permission

try:
    from services.brain_bridge import (
        ask_brain,
        flags as _brain_flags,
    )
except Exception:  # pragma: no cover - import guard for local dev
    ask_brain = None  # type: ignore[assignment]
    _brain_flags = None  # type: ignore[assignment]

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/brain")

# Permission: "governance:analyze" matches the existing semantics used by
# compliance/ask — answering questions is a write-ish action because it
# appends to the audit chain.
_ask_perm = Depends(require_org_permission("governance", "analyze"))


# ---------------------------------------------------------------------------
# Soft in-process rate limiter.
#
# The platform's RateLimitMiddleware enforces per-route caps via Redis; we
# add a cheap in-process sliding window here so that a runaway agent can't
# burst-fire the Ask-the-Brain endpoint past the configured per-org budget
# even when Redis is unreachable. The window is fixed to 60s and reset on
# process restart — that's intentional for a defense-in-depth limiter.
# ---------------------------------------------------------------------------
_RATE_WINDOW_S = 60.0
_rate_lock = Lock()
_rate_state: dict[int, deque[float]] = defaultdict(deque)


def _rate_limit_check(org_id: int, limit_per_min: int) -> None:
    if limit_per_min <= 0:
        return
    now = time.monotonic()
    with _rate_lock:
        window = _rate_state[org_id]
        while window and now - window[0] > _RATE_WINDOW_S:
            window.popleft()
        if len(window) >= limit_per_min:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "ask_rate_limited",
                    "message": (
                        f"Ask-the-Brain rate limit exceeded "
                        f"({limit_per_min}/min/org)."
                    ),
                },
            )
        window.append(now)


def _require_org_id(user: dict = Depends(get_current_user)) -> int:
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with an organisation",
        )
    return int(org_id)


def _disabled_envelope() -> dict[str, Any]:
    return {
        "code": "feature_disabled",
        "feature": "brain_ask",
        "message": (
            "Ask the Brain is not enabled for this deployment. "
            "Set BRAIN_ASK_ENABLED=true (and BRAIN_ENABLED=true) to opt in."
        ),
    }


@router.post(
    "/ask",
    response_model=BrainAskResponse,
)
async def brain_ask(
    body: BrainAskRequest,
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_ask_perm,
):
    """Route a question to the right Brain strategy and return a sourced answer.

    Always returns HTTP 200 once the feature is enabled — degraded
    answers carry ``degraded=true`` and an explanatory
    ``fallback_path`` so consumers can render a "no data" state
    without an error banner.
    """
    if (
        _brain_flags is None
        or not _brain_flags.ask
        or ask_brain is None
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_disabled_envelope(),
        )

    limit = int(getattr(_brain_flags, "ask_rate_limit_per_min_per_org", 0) or 0)
    _rate_limit_check(org_id, limit)

    # repo_scopes / repo_access_mode come from the JWT claim minted by the
    # repo-rbac agent (plan §4.4). When absent we default to ``all`` which
    # disables the per-repo citation filter — preserving back-compat.
    repo_scopes = user.get("repo_scopes") or []
    repo_access_mode = user.get("repo_access_mode") or "all"

    envelope = await ask_brain(
        org_id=org_id,
        question=body.question,
        intent_hint=body.intent_hint,
        context=body.context.model_dump(exclude_none=False),
        budget_tokens=body.budget_tokens,
        explain=body.explain,
        repo_scopes=list(repo_scopes),
        repo_access_mode=str(repo_access_mode),
        jwt=user,
    )
    if envelope is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_disabled_envelope(),
        )
    return BrainAskResponse(
        answer=envelope.get("answer") or "",
        strategy_used=envelope.get("strategy_used") or "unknown",
        intent=envelope.get("intent") or "unknown",
        citations=[BrainAskCitation(**c) for c in envelope.get("citations") or []],
        confidence=float(envelope.get("confidence") or 0.0),
        degraded=bool(envelope.get("degraded")),
        latency_ms=int(envelope.get("latency_ms") or 0),
        chain_hash=envelope.get("chain_hash"),
        fallback_path=list(envelope.get("fallback_path") or []),
        explain=envelope.get("explain"),
    )
