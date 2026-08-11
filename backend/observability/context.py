"""
Context propagation using Python contextvars.

Thread/async-safe context variables for request_id, user_id, user_email,
session_id, workflow_id, org_id.
These are set by middleware (FastAPI) and restored by Celery signal handlers.
"""

from __future__ import annotations

import uuid
from contextvars import ContextVar
from typing import Any

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
user_id_var: ContextVar[str | None] = ContextVar("user_id", default=None)
user_email_var: ContextVar[str | None] = ContextVar("user_email", default=None)
session_id_var: ContextVar[str | None] = ContextVar("session_id", default=None)
workflow_id_var: ContextVar[str | None] = ContextVar("workflow_id", default=None)
org_id_var: ContextVar[str | None] = ContextVar("org_id", default=None)


def get_request_id() -> str | None:
    return request_id_var.get()


def get_user_id() -> str | None:
    return user_id_var.get()


def get_user_email() -> str | None:
    return user_email_var.get()


def get_session_id() -> str | None:
    return session_id_var.get()


def get_workflow_id() -> str | None:
    return workflow_id_var.get()


def get_org_id() -> str | None:
    return org_id_var.get()


def set_context(
    *,
    request_id: str | None = None,
    user_id: str | None = None,
    user_email: str | None = None,
    session_id: str | None = None,
    workflow_id: str | None = None,
    org_id: str | None = None,
) -> None:
    """Set one or more context variables. Only non-None values are applied."""
    if request_id is not None:
        request_id_var.set(request_id)
    if user_id is not None:
        user_id_var.set(user_id)
    if user_email is not None:
        user_email_var.set(user_email)
    if session_id is not None:
        session_id_var.set(session_id)
    if workflow_id is not None:
        workflow_id_var.set(workflow_id)
    if org_id is not None:
        org_id_var.set(org_id)


def get_context_dict() -> dict[str, Any]:
    """Return current context as a dict (for logging, Sentry, PostHog, etc.)."""
    return {
        "request_id": request_id_var.get(),
        "user_id": user_id_var.get(),
        "user_email": user_email_var.get(),
        "session_id": session_id_var.get(),
        "workflow_id": workflow_id_var.get(),
        "org_id": org_id_var.get(),
    }


def generate_request_id() -> str:
    return str(uuid.uuid4())


def serialize_context() -> dict[str, str | None]:
    """Serialize context for Celery header propagation."""
    return get_context_dict()


def restore_context(ctx: dict[str, str | None]) -> None:
    """Restore context from a serialized dict (Celery task_prerun)."""
    if not ctx:
        return
    set_context(
        request_id=ctx.get("request_id"),
        user_id=ctx.get("user_id"),
        user_email=ctx.get("user_email"),
        session_id=ctx.get("session_id"),
        workflow_id=ctx.get("workflow_id"),
        org_id=ctx.get("org_id"),
    )
