"""
Async document-processing tasks.

These tasks align with the explicit processing flow:
- uploads only store documents
- processing runs on demand for an org
- only unprocessed documents are included in a run
"""

from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from celery_app import celery

logger = logging.getLogger(__name__)

_AI_ENGINE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "ai_engine",
)
if _AI_ENGINE_DIR not in sys.path:
    sys.path.insert(0, _AI_ENGINE_DIR)

_POLICY_RUN_TIMEOUT_SECONDS = 600


def _build_processing_sources(documents) -> list[dict[str, str]]:
    sources: list[dict[str, str]] = []
    for document in documents:
        path = Path(document.storage_path)
        if not path.exists():
            raise FileNotFoundError(f"Document file is missing on disk: {document.original_filename}")
        sources.append(
            {
                "name": document.original_filename or path.name,
                "path": str(path),
            }
        )
    return sources


def _emit_processed_documents_to_brain(org_id: int, documents, processed_at: datetime) -> None:
    """Best-effort Brain emit for uploaded org documents after processing."""
    try:
        from services.brain_bridge import fork_emit_raw_docs
    except Exception:
        logger.debug("Brain docs emit unavailable", exc_info=True)
        return

    event_time = processed_at.replace(tzinfo=timezone.utc).isoformat()
    for document in documents:
        try:
            path = Path(document.storage_path)
            body_excerpt = ""
            try:
                body_excerpt = path.read_text(encoding="utf-8", errors="replace")[:4000]
            except Exception:
                body_excerpt = f"[binary or unreadable document: {document.original_filename}]"

            fork_emit_raw_docs(
                {
                    "org_id": org_id,
                    "kind": "document_updated",
                    "event_time": event_time,
                    "actor": "document_processor",
                    "repo": "",
                    "source": "platform_upload",
                    "external_id": str(document.id),
                    "payload": {
                        "title": document.original_filename or document.filename,
                        "summary": f"{document.category or 'Document'} uploaded document processed into policy rules",
                        "authors": [],
                        "tags": [document.category or "Other", "uploaded_document"],
                        "body_excerpt": body_excerpt,
                    },
                }
            )
        except Exception:
            logger.debug(
                "Failed to fork-emit processed document to Brain: org_id=%s doc_id=%s",
                org_id,
                getattr(document, "id", None),
                exc_info=True,
            )


@celery.task(
    name="tasks.document_tasks.run_policy_engine_for_org",
    soft_time_limit=660,
    time_limit=720,
    ignore_result=False,
    max_retries=2,
    default_retry_delay=10,
)
def run_policy_engine_for_org(
    org_id: int,
    uploaded_filenames: list[str] | None = None,
    trace_id: str = "",
) -> dict:
    """Process all currently unprocessed org documents into ``org_rules.yaml``."""
    try:
        from database.db import get_db_session
        from database.repositories.document_repo import OrgDocumentRepository
        from integrations.agent_runner import run_policy_distillation_documents_safe

        with get_db_session() as db:
            repo = OrgDocumentRepository(db)
            documents = list(repo.list_unprocessed_for_org(org_id))
            if not documents:
                logger.info("Policy engine noop: org_id=%s trace=%s", org_id, trace_id)
                return {
                    "success": True,
                    "data": {
                        "status": "noop",
                        "processed_count": 0,
                        "rule_count": 0,
                    },
                    "errors": [],
                    "elapsed_ms": 0,
                }

            sources = _build_processing_sources(documents)
            document_ids = [document.id for document in documents]

        logger.info(
            "Policy engine started: org_id=%s count=%s trace=%s",
            org_id,
            len(document_ids),
            trace_id,
        )
        result = run_policy_distillation_documents_safe(
            org_id=org_id,
            source_documents=sources,
            timeout=_POLICY_RUN_TIMEOUT_SECONDS,
        )
        if not result.success:
            logger.warning(
                "Policy engine failed: org_id=%s errors=%s trace=%s",
                org_id,
                result.errors,
                trace_id,
            )
            return result.to_dict()

        processed_at = datetime.utcnow()
        with get_db_session() as db:
            repo = OrgDocumentRepository(db)
            latest_documents = [repo.get_for_org(org_id, document_id) for document_id in document_ids]
            to_mark = [document for document in latest_documents if document is not None]
            repo.mark_processed(to_mark, processed_at=processed_at)

        _emit_processed_documents_to_brain(org_id, to_mark, processed_at)

        logger.info(
            "Policy engine complete: org_id=%s processed=%s rules=%d path=%s elapsed=%dms trace=%s",
            org_id,
            len(document_ids),
            result.data.get("rule_count", 0),
            result.data.get("rules_path", ""),
            result.elapsed_ms,
            trace_id,
        )
        return {
            "success": True,
            "data": {
                "status": "processed",
                "processed_count": len(document_ids),
                "rule_count": result.data.get("rule_count", 0),
                "rules_path": result.data.get("rules_path", ""),
                "processed_at": processed_at.isoformat(),
            },
            "errors": [],
            "elapsed_ms": result.elapsed_ms,
        }

    except Exception as exc:
        logger.exception("Policy engine task crashed: org_id=%s trace=%s", org_id, trace_id)
        raise run_policy_engine_for_org.retry(exc=exc)
