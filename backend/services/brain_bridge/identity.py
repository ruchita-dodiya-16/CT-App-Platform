from __future__ import annotations

import hashlib
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from database.db import get_db_session
from database.models.integration_models import WebhookEvent
from database.models.organization_models import OrgRepository
from database.models.project_models import project_repositories

ChangeStatus = Literal["intent", "open", "merged", "closed", "rolled_back"]


class ChangeIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    change_id: str | None
    project_id: int | None
    repo_full_name: str | None
    pr_number: int | None
    branch: str | None
    head_sha: str | None
    change_status: ChangeStatus | None
    project_resolution: dict[str, Any]


def _coerce_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _coerce_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _stable_change_id(
    *,
    org_id: int,
    repo_full_name: str | None,
    pr_number: int | None,
    head_sha: str | None,
    branch: str | None,
) -> str | None:
    repo = _coerce_str(repo_full_name)
    if not repo:
        return None

    base_parts = [f"org:{org_id}", f"repo:{repo.lower()}"]
    prefix = "chg_pr"
    if pr_number is not None:
        base_parts.append(f"pr:{pr_number}")
    elif head_sha:
        prefix = "chg_commit"
        base_parts.append(f"sha:{head_sha.lower()}")
    elif branch:
        prefix = "chg_branch"
        base_parts.append(f"branch:{branch}")
    else:
        return None

    digest = hashlib.sha256("|".join(base_parts).encode("utf-8")).hexdigest()[:20]
    return f"{prefix}_{digest}"


def _metadata(webhook_event: WebhookEvent, contract_dict: dict[str, Any]) -> dict[str, Any]:
    metadata = contract_dict.get("metadata")
    if isinstance(metadata, dict):
        return dict(metadata)
    payload = webhook_event.metadata_payload
    if isinstance(payload, dict):
        return dict(payload)
    return {}


def _raw_payload(webhook_event: WebhookEvent) -> dict[str, Any]:
    payload = webhook_event.raw_payload
    return dict(payload) if isinstance(payload, dict) else {}


def _resolve_repo_full_name(metadata: dict[str, Any], raw_payload: dict[str, Any]) -> str | None:
    repository = raw_payload.get("repository")
    if isinstance(repository, dict):
        full_name = _coerce_str(repository.get("full_name"))
        if full_name:
            return full_name
        owner = _coerce_str((repository.get("owner") or {}).get("login")) if isinstance(repository.get("owner"), dict) else None
        name = _coerce_str(repository.get("name"))
        if owner and name:
            return f"{owner}/{name}"
    return (
        _coerce_str(metadata.get("repo_full_name"))
        or _coerce_str(metadata.get("repository"))
        or _coerce_str(metadata.get("repo"))
    )


def _resolve_pr_number(metadata: dict[str, Any], raw_payload: dict[str, Any]) -> int | None:
    pull_request = raw_payload.get("pull_request")
    if isinstance(pull_request, dict):
        pr_number = _coerce_int(pull_request.get("number"))
        if pr_number is not None:
            return pr_number
    return _coerce_int(metadata.get("pr_number"))


def _resolve_branch(metadata: dict[str, Any], raw_payload: dict[str, Any]) -> str | None:
    pull_request = raw_payload.get("pull_request")
    if isinstance(pull_request, dict):
        head = pull_request.get("head")
        if isinstance(head, dict):
            branch = _coerce_str(head.get("ref"))
            if branch:
                return branch
    ref = _coerce_str(metadata.get("ref"))
    if ref and ref.startswith("refs/heads/"):
        return ref.removeprefix("refs/heads/")
    return (
        _coerce_str(metadata.get("head_branch"))
        or _coerce_str(metadata.get("source_branch"))
        or _coerce_str(metadata.get("branch"))
    )


def _resolve_head_sha(metadata: dict[str, Any], raw_payload: dict[str, Any]) -> str | None:
    pull_request = raw_payload.get("pull_request")
    if isinstance(pull_request, dict):
        head = pull_request.get("head")
        if isinstance(head, dict):
            sha = _coerce_str(head.get("sha"))
            if sha:
                return sha
    return (
        _coerce_str(metadata.get("head_sha"))
        or _coerce_str(metadata.get("after"))
        or _coerce_str(metadata.get("sha"))
    )


def _resolve_change_status(
    webhook_event: WebhookEvent,
    contract_dict: dict[str, Any],
    metadata: dict[str, Any],
    raw_payload: dict[str, Any],
) -> ChangeStatus | None:
    explicit = _coerce_str(metadata.get("change_status"))
    if explicit in {"intent", "open", "merged", "closed", "rolled_back"}:
        return explicit

    event_type = _coerce_str(contract_dict.get("event_type") or webhook_event.event_type) or ""
    lowered = event_type.lower()
    if lowered == "pull_request.closed":
        merged = bool(metadata.get("merged"))
        if not merged:
            pull_request = raw_payload.get("pull_request")
            if isinstance(pull_request, dict):
                merged = bool(pull_request.get("merged"))
        return "merged" if merged else "closed"
    if lowered in {"pull_request.opened", "pull_request.reopened", "pull_request.synchronize"}:
        return "open"
    if lowered == "commit.push":
        commits = metadata.get("commits") or []
        if isinstance(commits, list) and any("revert" in str((item or {}).get("message", "")).lower() for item in commits if isinstance(item, dict)):
            return "rolled_back"
    if webhook_event.category == "pull_request":
        return "open"
    if webhook_event.category == "commit":
        return "intent"
    return None


def _resolve_project(
    *,
    org_id: int,
    repo_full_name: str | None,
    session_factory: Callable[[], AbstractContextManager[Session]],
) -> tuple[int | None, dict[str, Any]]:
    if not repo_full_name:
        return None, {"strategy": "lowest_project_id", "repo_id": None, "candidates": []}
    with session_factory() as session:
        rows = (
            session.query(project_repositories.c.project_id, OrgRepository.id)
            .join(OrgRepository, OrgRepository.id == project_repositories.c.repo_id)
            .filter(
                OrgRepository.organization_id == org_id,
                OrgRepository.full_name == repo_full_name,
            )
            .order_by(project_repositories.c.project_id.asc())
            .all()
        )
    candidates = [int(project_id) for project_id, _repo_id in rows]
    repo_id = int(rows[0][1]) if rows else None
    project_id = candidates[0] if candidates else None
    return project_id, {
        "strategy": "lowest_project_id",
        "repo_id": repo_id,
        "candidates": candidates,
    }


def resolve_change_identity(
    webhook_event: WebhookEvent,
    contract_dict: dict[str, Any],
    *,
    session_factory: Callable[[], AbstractContextManager[Session]] = get_db_session,
) -> ChangeIdentity:
    metadata = _metadata(webhook_event, contract_dict)
    raw_payload = _raw_payload(webhook_event)
    repo_full_name = _resolve_repo_full_name(metadata, raw_payload)
    project_id, project_resolution = _resolve_project(
        org_id=webhook_event.org_id,
        repo_full_name=repo_full_name,
        session_factory=session_factory,
    )
    pr_number = _resolve_pr_number(metadata, raw_payload)
    branch = _resolve_branch(metadata, raw_payload)
    head_sha = _resolve_head_sha(metadata, raw_payload)
    return ChangeIdentity(
        change_id=_stable_change_id(
            org_id=webhook_event.org_id,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            head_sha=head_sha,
            branch=branch,
        ),
        project_id=project_id,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        branch=branch,
        head_sha=head_sha,
        change_status=_resolve_change_status(webhook_event, contract_dict, metadata, raw_payload),
        project_resolution=project_resolution,
    )
