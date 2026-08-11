"""Organization document management API."""

from __future__ import annotations

import hashlib
import logging
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.responses import FileResponse

from celery_app import celery as _celery_app
from database.db import get_db_session
from database.models.user_models import User
from database.repositories.document_repo import OrgDocumentRepository
from services.rbac import require_org_permission

logger = logging.getLogger(__name__)

_AI_ENGINE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "ai_engine",
)
if _AI_ENGINE_DIR not in sys.path:
    sys.path.insert(0, _AI_ENGINE_DIR)

router = APIRouter(prefix="/organizations/{org_id}", tags=["Documents"])

VALID_CATEGORIES = {"SOP", "Policy", "Compliance", "Standards", "Other"}
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB


def _ensure_workspace(org_id: int) -> Path:
    """Initialise the full org workspace and return the uploaded_docs dir.

    Delegates to ``workspace_manager.ensure_org_workspace`` so that the
    canonical directory structure (uploaded_docs, rules, project_workspace)
    is always present before the first file lands.
    """
    from policy_intelligence.workspace_manager import ensure_org_workspace

    org_dir = ensure_org_workspace(str(org_id))
    return org_dir / "uploaded_docs"


# ── List documents ─────────────────────────────────────────────────────


@router.get("/documents")
async def list_documents(
    org_id: int,
    category: str | None = Query(None),
    search: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    ctx=Depends(require_org_permission("documents", "read")),
):
    """List organization documents with optional filters."""
    with get_db_session() as db:
        repo = OrgDocumentRepository(db)
        docs = repo.list_for_org(org_id, category=category, search=search, limit=limit, offset=offset)
        total = repo.count_for_org(org_id)
        user_ids = {d.uploaded_by for d in docs if d.uploaded_by}
        id_to_user = {}
        if user_ids:
            for u in db.query(User).filter(User.id.in_(user_ids)).all():
                id_to_user[u.id] = u
        out = []
        for d in docs:
            row = d.to_dict()
            u = id_to_user.get(d.uploaded_by)
            if u:
                row["uploaded_by_name"] = u.user_name
                row["uploaded_by_email"] = u.email
            out.append(row)
    return {
        "documents": out,
        "total": total,
    }


# ── Upload document ────────────────────────────────────────────────────


@router.post("/documents", status_code=201)
async def upload_document(
    org_id: int,
    file: UploadFile = File(...),
    category: str = Form("Other"),
    ctx=Depends(require_org_permission("documents", "write")),
):
    """Upload a new document to the organization."""
    if category not in VALID_CATEGORIES:
        cats = ", ".join(sorted(VALID_CATEGORIES))
        raise HTTPException(
            status_code=400,
            detail=f"Invalid category: {cats}",
        )

    contents = await file.read()
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File too large (max 50 MB)")

    content_hash = hashlib.sha256(contents).hexdigest()

    # Reject duplicate content before touching the filesystem
    with get_db_session() as db:
        repo = OrgDocumentRepository(db)
        existing = repo.find_by_hash(org_id, content_hash)
        if existing:
            raise HTTPException(
                status_code=409,
                detail=f"Duplicate: identical content already uploaded as '{existing.original_filename}'",
            )

    upload_path = _ensure_workspace(org_id)

    original = file.filename or "unknown"
    stem = Path(original).stem
    ext = Path(original).suffix
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    stored_name = f"{stem}_{ts}_{uuid.uuid4().hex[:8]}{ext}"

    dest = upload_path / stored_name

    # Atomic write: write to a temp file in the same directory then rename
    fd, tmp_path = tempfile.mkstemp(dir=str(upload_path), suffix=ext)
    closed = False
    try:
        os.write(fd, contents)
        os.close(fd)
        closed = True
        Path(tmp_path).replace(dest)
    except BaseException:
        if not closed:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    with get_db_session() as db:
        repo = OrgDocumentRepository(db)
        doc = repo.create(
            org_id=org_id,
            filename=stored_name,
            original_filename=original,
            category=category,
            content_type=file.content_type,
            size=len(contents),
            storage_path=str(dest),
            content_hash=content_hash,
            uploaded_by=ctx.user_id,
        )
        result = doc.to_dict()

    return result


def _build_processing_sources(documents) -> list[dict[str, str]]:
    sources: list[dict[str, str]] = []
    for document in documents:
        path = Path(document.storage_path)
        if not path.exists():
            raise HTTPException(
                status_code=409,
                detail=(f"Document file is missing on disk: {document.original_filename}"),
            )
        sources.append(
            {
                "name": document.original_filename or path.name,
                "path": str(path),
            }
        )
    return sources


@router.post("/process-documents", status_code=202)
async def process_documents(
    org_id: int,
    ctx=Depends(require_org_permission("documents", "write")),
):
    """Dispatch async document processing; returns 202 with a task_id to poll."""
    from tasks.document_tasks import run_policy_engine_for_org

    with get_db_session() as db:
        repo = OrgDocumentRepository(db)
        documents = list(repo.list_unprocessed_for_org(org_id))
        if not documents:
            return {
                "status": "noop",
                "message": "No new documents to process",
                "task_id": None,
                "processed_count": 0,
            }

        # Validate that files exist on disk before queuing the task.
        _build_processing_sources(documents)

    trace_id = uuid.uuid4().hex
    task = run_policy_engine_for_org.delay(org_id=org_id, trace_id=trace_id)

    logger.info(
        "Document processing dispatched: org_id=%s task_id=%s requested_by=%s",
        org_id,
        task.id,
        ctx.user_id,
    )
    return {
        "status": "queued",
        "message": f"Processing {len(documents)} document(s) in the background",
        "task_id": task.id,
        "document_count": len(documents),
    }


@router.get("/process-documents/status/{task_id}")
async def get_processing_status(
    org_id: int,
    task_id: str,
    ctx=Depends(require_org_permission("documents", "read")),
):
    """Poll the status of a background document-processing task."""
    result = _celery_app.AsyncResult(task_id)
    state = result.state  # PENDING | STARTED | SUCCESS | FAILURE | RETRY

    payload: dict = {"task_id": task_id, "state": state}

    if state == "SUCCESS":
        task_result = result.result or {}
        data = task_result.get("data", {})
        payload.update(
            {
                "status": data.get("status", "processed"),
                "processed_count": data.get("processed_count", 0),
                "rule_count": data.get("rule_count", 0),
                "rules_path": data.get("rules_path", ""),
                "processed_at": data.get("processed_at", ""),
            }
        )
    elif state == "FAILURE":
        exc = result.result
        payload["error"] = str(exc) if exc else "Document processing failed"
    elif state in ("STARTED", "RETRY"):
        payload["message"] = "Processing in progress…"
    else:
        payload["message"] = "Task is queued and will start shortly"

    return payload


# ── Get / download document ────────────────────────────────────────────


@router.get("/documents/{doc_id}")
async def get_document(
    org_id: int,
    doc_id: int,
    ctx=Depends(require_org_permission("documents", "read")),
):
    """Get document metadata or download file."""
    with get_db_session() as db:
        repo = OrgDocumentRepository(db)
        doc = repo.get_for_org(org_id, doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        file_path = doc.storage_path
        if not os.path.exists(file_path):
            return doc.to_dict()
        return FileResponse(
            file_path,
            filename=doc.original_filename,
            media_type=doc.content_type or "application/octet-stream",
        )


# ── Update document metadata ──────────────────────────────────────────


@router.patch("/documents/{doc_id}")
async def update_document(
    org_id: int,
    doc_id: int,
    category: str | None = None,
    ctx=Depends(require_org_permission("documents", "write")),
):
    """Update document metadata (category)."""
    with get_db_session() as db:
        repo = OrgDocumentRepository(db)
        doc = repo.get_for_org(org_id, doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")

        updates = {}
        if category is not None:
            if category not in VALID_CATEGORIES:
                cats = ", ".join(sorted(VALID_CATEGORIES))
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid category: {cats}",
                )
            updates["category"] = category

        if updates:
            repo.update(doc, **updates)
        result = doc.to_dict()
    return result


# ── Delete document ────────────────────────────────────────────────────


@router.delete("/documents/{doc_id}", status_code=204)
async def delete_document(
    org_id: int,
    doc_id: int,
    ctx=Depends(require_org_permission("documents", "delete")),
):
    """Delete a document and its stored file."""
    with get_db_session() as db:
        repo = OrgDocumentRepository(db)
        doc = repo.get_for_org(org_id, doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")

        if os.path.exists(doc.storage_path):
            try:
                os.remove(doc.storage_path)
            except OSError:
                logger.warning("Could not delete file %s", doc.storage_path)

        repo.delete(doc)
