"""
PolicyDistillerAgent runner (Phase 2).

The Claude SDK agent reads org documents from the org workspace and writes
``rules/org_rules.yaml`` itself via scoped MCP tools.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import yaml

from policy_intelligence.json_extract import parse_json_object
from policy_intelligence.rules_schema import validate_rules_document
from policy_intelligence.sdk_runner import run_policy_intelligence_agent
from policy_intelligence.workspace_manager import ensure_org_workspace, org_rules_path
from policy_intelligence.yaml_store import load_rules, save_rules

logger = logging.getLogger(__name__)

_DOC_CHAR_CAP = 30_000
_TOTAL_DOC_CHAR_CAP = 200_000


def _document_text(doc: dict[str, Any]) -> str:
    for key in ("content", "text", "body"):
        value = doc.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _render_document_sections(documents: list[dict[str, Any]]) -> str:
    remaining = _TOTAL_DOC_CHAR_CAP
    rendered: list[str] = []
    for index, doc in enumerate(documents, start=1):
        name = str((doc or {}).get("name") or (doc or {}).get("path") or f"document_{index}").strip()
        content = _document_text(doc)
        if not content or remaining <= 0:
            continue
        content = content[: min(_DOC_CHAR_CAP, remaining)]
        remaining -= len(content)
        rendered.append(f"--- Document {index}: {name} ---\n{content}\n")
    return "\n".join(rendered).strip()


def _distiller_user_message(org_id: str, documents: list[dict[str, Any]]) -> str:
    names = [
        str((doc or {}).get("name") or (doc or {}).get("path") or "").strip()
        for doc in documents
        if str((doc or {}).get("name") or (doc or {}).get("path") or "").strip()
    ]
    summary = "\n".join(f"- {name}" for name in names[:200]) or "- (discover from uploaded_docs)"
    doc_sections = _render_document_sections(documents)
    return (
        f"Organisation id: {org_id}\n"
        "Use the org-scoped tools to inspect `uploaded_docs/`, read the documents, "
        "and write a validated `rules/org_rules.yaml` file.\n"
        "Prefer to include obligations from every uploaded document. If an existing "
        "`rules/org_rules.yaml` file is present, merge and deduplicate instead of "
        "discarding still-valid rules.\n"
        "If the write tool is unavailable, return ONLY a full YAML document with top-level "
        "key `rules` so the caller can persist it.\n"
        "Candidate documents from the caller:\n"
        f"{summary}\n"
        "Document contents provided inline for reliability:\n"
        f"{doc_sections or '(no inline document content available)'}\n"
    )


def _persist_rules_from_agent_output(org_id: str, summary: str) -> bool:
    rules_path = org_rules_path(org_id)

    parsed_yaml = None
    stripped = summary.strip()
    if stripped.startswith("```"):
        stripped = stripped.removeprefix("```yaml").removeprefix("```json").removeprefix("```")
        stripped = stripped.removesuffix("```").strip()

    try:
        parsed_yaml = yaml.safe_load(stripped)
    except yaml.YAMLError:
        parsed_yaml = None

    if isinstance(parsed_yaml, dict) and isinstance(parsed_yaml.get("rules"), list):
        save_rules(rules_path, validate_rules_document(parsed_yaml))
        return True

    try:
        data = parse_json_object(summary)
    except (ValueError, json.JSONDecodeError):
        return False

    rules = data.get("rules")
    if not isinstance(rules, list):
        return False
    save_rules(rules_path, validate_rules_document({"rules": rules}))
    return True


def run_policy_distiller_agent(
    org_id: str,
    documents: list[dict[str, Any]],
    *,
    cwd: str | None = None,
    model: str | None = None,
) -> list[dict[str, Any]]:
    """
    Run the PolicyDistiller Claude SDK agent.

    The agent reads files from ``organization_workspace/<org_id>/uploaded_docs`` and
    writes ``organization_workspace/<org_id>/rules/org_rules.yaml`` using scoped tools.
    Returns the validated rules loaded from that file.
    """
    if not documents:
        return []
    org_dir = ensure_org_workspace(org_id)
    user_message = _distiller_user_message(org_id, documents)
    summary = run_policy_intelligence_agent(
        agent_key="policy_distiller",
        user_message=user_message,
        org_id=org_id,
        cwd=cwd or str(org_dir),
        model=model,
    )
    rules_path = org_rules_path(org_id)
    if not rules_path.is_file():
        if _persist_rules_from_agent_output(org_id, summary):
            logger.info(
                "Policy distiller fallback persisted rules file org_id=%s path=%s",
                org_id,
                rules_path,
            )
        else:
            raise ValueError(f"Policy distiller did not create rules/org_rules.yaml (agent summary={summary[:500]!r})")
    if not rules_path.is_file():
        raise ValueError(f"Policy distiller did not create rules/org_rules.yaml (agent summary={summary[:500]!r})")
    records = load_rules(rules_path)
    logger.info(
        "Policy distiller wrote rules file org_id=%s path=%s count=%s",
        org_id,
        rules_path,
        len(records),
    )
    return [record.to_dict() for record in records]
