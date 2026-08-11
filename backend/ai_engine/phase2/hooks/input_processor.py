"""
Hook input processor — normalizes raw IDE hook payloads into structured objects.

Accepts both dict payloads (from HTTP/JSON) and keyword arguments. Handles
missing or malformed fields gracefully with safe defaults.
"""

from __future__ import annotations

import logging
from typing import Any

from phase2.schemas.hook_payloads import FileContext, PostHookPayload, PreHookPayload

logger = logging.getLogger(__name__)


def _clean_str(v: Any) -> str:
    if v is None:
        return ""
    return str(v).strip()


def _parse_files(raw: Any) -> list[FileContext]:
    """Extract file context list from various input shapes."""
    if not raw:
        return []
    if not isinstance(raw, list):
        return []
    out: list[FileContext] = []
    for item in raw:
        if isinstance(item, str):
            out.append(FileContext(path=item.strip()))
        elif isinstance(item, dict):
            out.append(
                FileContext(
                    path=_clean_str(item.get("path")),
                    language=_clean_str(item.get("language")),
                    repository=_clean_str(item.get("repository")),
                )
            )
        elif isinstance(item, FileContext):
            out.append(item)
    return out


def process_pre_hook(payload: dict[str, Any]) -> PreHookPayload:
    """Normalize a raw pre-generation hook payload.

    Expected keys: ``user_prompt``, ``org_id``, ``project_id``.
    Optional: ``files``, ``repository``, ``metadata``.
    """
    return PreHookPayload(
        user_prompt=_clean_str(payload.get("user_prompt")),
        org_id=_clean_str(payload.get("org_id")),
        project_id=_clean_str(payload.get("project_id")),
        files=_parse_files(payload.get("files")),
        repository=_clean_str(payload.get("repository")),
        metadata=dict(payload.get("metadata") or {}),
    )


def process_post_hook(payload: dict[str, Any]) -> PostHookPayload:
    """Normalize a raw post-generation hook payload.

    Expected keys: ``diff``, ``org_id``, ``project_id``.
    Optional: ``intent_hint``, ``files``, ``repository``, ``metadata``.
    """
    return PostHookPayload(
        diff=_clean_str(payload.get("diff") or payload.get("code_or_diff") or payload.get("code")),
        org_id=_clean_str(payload.get("org_id")),
        project_id=_clean_str(payload.get("project_id")),
        intent_hint=_clean_str(payload.get("intent_hint")),
        files=_parse_files(payload.get("files")),
        repository=_clean_str(payload.get("repository")),
        metadata=dict(payload.get("metadata") or {}),
    )
