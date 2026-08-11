# -*- coding: utf-8 -*-
"""
Organization Context Pack Builder
=================================

Builds a normalized org-wide JSON context pack from heterogeneous files (PDF, Office,
Markdown, CSV, images) for LLM / IDE / policy grounding.

Routing (high level):
1) PDF: deterministic text extraction first (pypdf). If text is missing, too thin per page,
   or looks like low-signal garbage, Gemini multimodal OCR on the PDF. If extraction is weak,
   sparse vs. long source, or APIs fail, Anthropic reads the PDF (and prior JSON context).
2) Images: Gemini OCR/visual first; Anthropic on failure.
3) Other structured formats (docx, pptx, xlsx, csv, md, txt): deterministic parsers first,
   then Gemini on extracted text. Parser/API failures or low confidence: Anthropic fallback.

External libraries (see end of file for pip install line):
    python-dotenv, pandas, openpyxl, python-docx, python-pptx, pypdf, requests,
    anthropic, google-generativeai, Pillow
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import mimetypes
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

# -----------------------------------------------------------------------------
# Logging
# -----------------------------------------------------------------------------

logger = logging.getLogger(__name__)
if not logging.root.handlers:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


# -----------------------------------------------------------------------------
# JSON helpers
# -----------------------------------------------------------------------------


def _safe_json_loads(text: str) -> dict[str, Any]:
    """Parse JSON from model output; strip markdown fences if present."""
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    try:
        out = json.loads(s)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON from model: {e}") from e
    if not isinstance(out, dict):
        raise ValueError("Model JSON root must be an object")
    return out


def _json_dumps_pretty(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


# -----------------------------------------------------------------------------
# File type + OCR routing
# -----------------------------------------------------------------------------


def detect_file_type(file_path: str) -> str:
    """
    Detect normalized file type from extension.

    Returns one of: pdf, docx, pptx, xlsx, csv, md, txt, image, unknown.
    """
    ext = os.path.splitext(file_path)[1].lower().lstrip(".")
    mapping = {
        "pdf": "pdf",
        "docx": "docx",
        "pptx": "pptx",
        "ppt": "pptx",
        "xlsx": "xlsx",
        "xlsm": "xlsx",
        "xls": "xlsx",
        "csv": "csv",
        "md": "md",
        "markdown": "md",
        "txt": "txt",
        "text": "txt",
        "png": "image",
        "jpg": "image",
        "jpeg": "image",
        "webp": "image",
    }
    return mapping.get(ext, "unknown")


def needs_ocr(file_path: str, file_type: str) -> bool:
    """
    Decide if the file should go *directly* to Gemini multimodal OCR/visual path.

    Images: always True. PDF: False here — PDFs are handled in ``process_single_document``
    by parsing text first, then calling Gemini OCR only when heuristics say it is needed.
    """
    _ = file_path  # reserved for future heuristics
    if file_type == "image":
        return True
    return False


# Heuristics for when parsed PDF text is insufficient → Gemini OCR on the file.
PDF_MIN_TOTAL_CHARS = 64
PDF_MIN_CHARS_PER_PAGE = 35
PDF_GARBLED_MIN_LEN = 200
PDF_GARBLED_MAX_LETTER_RATIO = 0.08


def _letter_ratio(text: str) -> float:
    """Share of alphabetic characters in ``text`` (0..1)."""
    if not text:
        return 0.0
    letters = sum(1 for c in text if c.isalpha())
    return letters / max(len(text), 1)


def pdf_needs_gemini_ocr(normalized: dict[str, Any]) -> bool:
    """
    Return True if parsed PDF text suggests a scan, empty layer, or garbage — use Gemini OCR.

    Exposed for tests; internal PDF pipeline uses the same rules.
    """
    raw = (normalized.get("raw_text") or "").strip()
    pages = int(normalized.get("pdf_page_count") or 0)
    if not raw:
        return True
    if len(raw) < PDF_MIN_TOTAL_CHARS:
        return True
    if pages > 0:
        per_page = len(raw) / max(pages, 1)
        if per_page < PDF_MIN_CHARS_PER_PAGE:
            return True
    if len(raw) >= PDF_GARBLED_MIN_LEN and _letter_ratio(raw) < PDF_GARBLED_MAX_LETTER_RATIO:
        return True
    return False


def _pdf_extraction_needs_anthropic(ctx: dict[str, Any], normalized: dict[str, Any] | None) -> bool:
    """
    True when confidence/structure is weak, or when there is long parsed text but almost
    no structured extraction (likely messy or unstructured PDF body).
    """
    if _extraction_is_weak(ctx):
        return True
    if not normalized:
        return False
    raw = (normalized.get("raw_text") or "").strip()
    if len(raw) < 500:
        return False
    conf = float(ctx.get("confidence") or 0.0)
    has_body = bool(ctx.get("sections") or ctx.get("rules") or ctx.get("definitions") or ctx.get("systems"))
    if conf >= 0.75 and has_body:
        return False
    if len(raw) >= 500 and not has_body:
        return True
    return False


def _stable_doc_id(file_path: str) -> str:
    h = hashlib.sha256(os.path.abspath(file_path).encode("utf-8", errors="surrogateescape")).hexdigest()
    return h[:24]


# -----------------------------------------------------------------------------
# Deterministic parsers
# -----------------------------------------------------------------------------


def _read_text_utf8(file_path: str) -> str:
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def _split_md_blocks(text: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    lines = text.splitlines()
    current: list[str] = []
    current_heading: str | None = None

    def flush_paragraph() -> None:
        nonlocal current
        body = "\n".join(current).strip()
        if body:
            blocks.append(
                {
                    "type": "paragraph",
                    "heading": current_heading,
                    "text": body,
                }
            )
        current = []

    heading_re = re.compile(r"^(#{1,6})\s+(.*)$")
    for line in lines:
        m = heading_re.match(line)
        if m:
            flush_paragraph()
            current_heading = m.group(2).strip()
            blocks.append({"type": "heading", "level": len(m.group(1)), "text": current_heading})
            continue
        current.append(line)
    flush_paragraph()
    return blocks


def parse_text_file(file_path: str) -> dict[str, Any]:
    """Parse plain text or markdown into raw text and lightweight structured blocks."""
    raw = _read_text_utf8(file_path)
    ext = os.path.splitext(file_path)[1].lower()
    if ext in (".md", ".markdown"):
        structured_blocks = _split_md_blocks(raw)
    else:
        structured_blocks = [{"type": "paragraph", "text": p.strip()} for p in raw.split("\n\n") if p.strip()]
    return {"raw_text": raw, "structured_blocks": structured_blocks}


def parse_docx_file(file_path: str) -> dict[str, Any]:
    """Extract paragraphs, headings (by style), and table text from DOCX."""
    try:
        import docx  # type: ignore[import-untyped]
    except ImportError as e:
        raise RuntimeError("python-docx is required for DOCX parsing") from e

    document = docx.Document(file_path)
    structured_blocks: list[dict[str, Any]] = []
    parts: list[str] = []

    for p in document.paragraphs:
        text = (p.text or "").strip()
        if not text:
            continue
        style = (p.style.name if p.style else "") or ""
        if style.lower().startswith("heading"):
            structured_blocks.append({"type": "heading", "style": style, "text": text})
        else:
            structured_blocks.append({"type": "paragraph", "text": text})
        parts.append(text)

    tables_out: list[dict[str, Any]] = []
    for ti, table in enumerate(document.tables):
        rows: list[list[str]] = []
        for row in table.rows:
            rows.append([(cell.text or "").strip() for cell in row.cells])
        structured_blocks.append({"type": "table", "index": ti, "rows": rows})
        tables_out.append({"title": f"table_{ti + 1}", "rows": rows})

    raw_text = "\n".join(parts)
    return {"raw_text": raw_text, "structured_blocks": structured_blocks, "tables": tables_out}


def parse_pptx_file(file_path: str) -> dict[str, Any]:
    """Extract slide titles, shape text, and speaker notes from PPTX."""
    try:
        from pptx import Presentation  # type: ignore[import-untyped]
    except ImportError as e:
        raise RuntimeError("python-pptx is required for PPTX parsing") from e

    prs = Presentation(file_path)
    structured_blocks: list[dict[str, Any]] = []
    all_text: list[str] = []

    for si, slide in enumerate(prs.slides):
        slide_chunks: list[str] = []
        if slide.shapes.title and slide.shapes.title.text:
            t = slide.shapes.title.text.strip()
            structured_blocks.append({"type": "slide_title", "slide": si + 1, "text": t})
            slide_chunks.append(t)
        for shape in slide.shapes:
            if not hasattr(shape, "text"):
                continue
            tx = (getattr(shape, "text", "") or "").strip()
            if tx and shape != slide.shapes.title:
                slide_chunks.append(tx)
                structured_blocks.append({"type": "slide_text", "slide": si + 1, "text": tx})
        notes_text = ""
        if slide.has_notes_slide and slide.notes_slide and slide.notes_slide.notes_text_frame:
            notes_text = (slide.notes_slide.notes_text_frame.text or "").strip()
            if notes_text:
                structured_blocks.append({"type": "speaker_notes", "slide": si + 1, "text": notes_text})
        combined = "\n".join(slide_chunks + ([f"Notes: {notes_text}"] if notes_text else []))
        all_text.append(f"--- Slide {si + 1} ---\n{combined}".strip())

    raw_text = "\n\n".join(all_text)
    return {"raw_text": raw_text, "structured_blocks": structured_blocks, "slides": len(prs.slides)}


def parse_excel_or_csv(file_path: str) -> dict[str, Any]:
    """Load spreadsheets or CSV; capture sheet names, headers, and preview rows."""
    try:
        import pandas as pd  # type: ignore[import-untyped]
    except ImportError as e:
        raise RuntimeError("pandas is required for Excel/CSV parsing") from e

    ext = os.path.splitext(file_path)[1].lower()
    structured_blocks: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    text_parts: list[str] = []

    if ext == ".csv":
        df = pd.read_csv(file_path)
        headers = [str(c) for c in df.columns.tolist()]
        preview = df.head(15)
        rows = preview.astype(str).values.tolist()
        structured_blocks.append({"type": "sheet", "name": "csv", "headers": headers, "preview_rows": rows})
        tables.append({"title": "csv", "headers": headers, "preview_rows": rows})
        text_parts.append(f"CSV columns: {headers}\n" + preview.to_csv(index=False))
    else:
        xl = pd.ExcelFile(file_path)
        for sheet in xl.sheet_names:
            df = pd.read_excel(file_path, sheet_name=sheet, nrows=50)
            headers = [str(c) for c in df.columns.tolist()]
            preview = df.head(15)
            rows = preview.astype(str).values.tolist()
            structured_blocks.append({"type": "sheet", "name": sheet, "headers": headers, "preview_rows": rows})
            tables.append({"title": sheet, "headers": headers, "preview_rows": rows})
            text_parts.append(f"Sheet: {sheet}\nColumns: {headers}\n" + preview.to_csv(index=False))

    raw_text = "\n\n".join(text_parts)
    return {"raw_text": raw_text, "structured_blocks": structured_blocks, "tables": tables}


def parse_pdf_file(file_path: str) -> dict[str, Any]:
    """
    Extract text per page using pypdf (fallback: PyPDF2). No OCR — scans may yield empty text.

    Returns ``raw_text``, ``structured_blocks`` (one block per page), and ``page_count``.
    """
    try:
        from pypdf import PdfReader  # type: ignore[import-untyped]
    except ImportError:
        try:
            from PyPDF2 import PdfReader  # type: ignore[import-untyped]
        except ImportError as e:
            raise RuntimeError("pypdf (or PyPDF2) is required for PDF text extraction") from e

    reader = PdfReader(file_path)
    structured_blocks: list[dict[str, Any]] = []
    parts: list[str] = []
    n_pages = len(reader.pages)
    for i, page in enumerate(reader.pages):
        try:
            t = (page.extract_text() or "").strip()
        except Exception:
            t = ""
        structured_blocks.append({"type": "pdf_page", "page": i + 1, "text": t})
        if t:
            parts.append(f"--- Page {i + 1} ---\n{t}")
    raw_text = "\n\n".join(parts)
    return {
        "raw_text": raw_text,
        "structured_blocks": structured_blocks,
        "page_count": n_pages,
    }


# -----------------------------------------------------------------------------
# Normalization
# -----------------------------------------------------------------------------


def normalize_file(file_path: str) -> dict[str, Any]:
    """
    Detect type and run deterministic extraction into a stable intermediate document.

    Raises if file type is unknown or unsupported for deterministic parsing.
    """
    if not os.path.isfile(file_path):
        raise FileNotFoundError(file_path)

    file_type = detect_file_type(file_path)
    doc_id = _stable_doc_id(file_path)
    file_name = os.path.basename(file_path)
    base: dict[str, Any] = {
        "doc_id": doc_id,
        "file_name": file_name,
        "file_path": os.path.abspath(file_path),
        "file_type": file_type,
        "raw_text": "",
        "structured_blocks": [],
        "tables": [],
        "images": [],
    }

    if file_type in ("md", "txt"):
        parsed = parse_text_file(file_path)
    elif file_type == "docx":
        parsed = parse_docx_file(file_path)
    elif file_type == "pptx":
        parsed = parse_pptx_file(file_path)
    elif file_type in ("xlsx", "csv"):
        parsed = parse_excel_or_csv(file_path)
    elif file_type == "pdf":
        parsed = parse_pdf_file(file_path)
    else:
        raise ValueError(f"No deterministic parser for file_type={file_type}")

    base["raw_text"] = parsed.get("raw_text", "")
    base["structured_blocks"] = parsed.get("structured_blocks", [])
    if "tables" in parsed:
        base["tables"] = parsed["tables"]
    if file_type == "pdf" and "page_count" in parsed:
        base["pdf_page_count"] = int(parsed["page_count"])
    return base


def _minimal_normalized_for_visual(file_path: str) -> dict[str, Any]:
    file_type = detect_file_type(file_path)
    return {
        "doc_id": _stable_doc_id(file_path),
        "file_name": os.path.basename(file_path),
        "file_path": os.path.abspath(file_path),
        "file_type": file_type,
        "raw_text": "",
        "structured_blocks": [],
        "tables": [],
        "images": [],
    }


# -----------------------------------------------------------------------------
# Prompts
# -----------------------------------------------------------------------------

GEMINI_MULTIMODAL_PROMPT = """You are an enterprise knowledge extractor. Analyze the attached document
(images, scanned pages, slides, or PDF pages). Extract faithful organization context.

Rules:
- Output a single JSON object only (no markdown fences, no commentary).
- Use the exact key structure below. Use empty arrays when a section has no items.
- Do not invent facts not supported by the document; set confidence lower if uncertain.
- For tables/images, summarize only what is visible.

Required JSON shape:
{
  "doc_id": "string",
  "title": "string",
  "doc_type": "string",
  "category": "policy | architecture | process | compliance | inventory | visual | other",
  "summary": {
    "purpose": "string",
    "domains": ["string"],
    "audience": ["string"]
  },
  "sections": [{"heading": "string", "summary": "string", "key_points": ["string"]}],
  "definitions": [{"term": "string", "meaning": "string"}],
  "systems": [{"name": "string", "type": "service | database | api | infra | unknown", "description": "string"}],
  "rules": [{
    "policy": "string",
    "rule_type": "requirement | prohibition | exception | workflow",
    "applies_to": ["string"],
    "checkable": true,
    "check_hint": "string",
    "severity": "low | medium | high"
  }],
  "tables": [{"title": "string", "summary": "string"}],
  "images": [{"description": "string", "meaning": "string"}],
  "confidence": 0.0
}

Use this doc_id verbatim: {{DOC_ID}}
"""


GEMINI_STRUCTURED_TEXT_PROMPT = """You extract structured organization context from text that was already
parsed from office/markdown/csv files. Stay faithful to the source; do not hallucinate.

Output one JSON object only (no markdown fences). Fill unused arrays as [].

Schema:
{
  "doc_id": "string",
  "title": "string",
  "doc_type": "string",
  "category": "policy | architecture | process | compliance | inventory | visual | other",
  "summary": {"purpose": "string", "domains": ["string"], "audience": ["string"]},
  "sections": [{"heading": "string", "summary": "string", "key_points": ["string"]}],
  "definitions": [{"term": "string", "meaning": "string"}],
  "systems": [{"name": "string", "type": "service | database | api | infra | unknown", "description": "string"}],
  "rules": [{
    "policy": "string",
    "rule_type": "requirement | prohibition | exception | workflow",
    "applies_to": ["string"],
    "checkable": true,
    "check_hint": "string",
    "severity": "low | medium | high"
  }],
  "tables": [{"title": "string", "summary": "string"}],
  "images": [{"description": "string", "meaning": "string"}],
  "confidence": 0.0
}

Use this doc_id verbatim: {{DOC_ID}}

--- SOURCE TEXT ---
{{SOURCE_TEXT}}
"""


ANTHROPIC_FALLBACK_PROMPT = """You are a careful document analyst. Reconstruct organization meaning from
the provided materials. Extract policies, systems, workflows, and definitions conservatively.

Strict rules:
- Return ONLY valid JSON (no markdown, no prose outside JSON).
- If information is missing, use empty strings or empty arrays; do not invent specifics.
- Prefer quoting or paraphrasing only what is supported by the input.
- confidence should reflect how well the input supports the extraction.

JSON schema (same keys as required):
{
  "doc_id": "string",
  "title": "string",
  "doc_type": "string",
  "category": "policy | architecture | process | compliance | inventory | visual | other",
  "summary": {"purpose": "string", "domains": ["string"], "audience": ["string"]},
  "sections": [{"heading": "string", "summary": "string", "key_points": ["string"]}],
  "definitions": [{"term": "string", "meaning": "string"}],
  "systems": [{"name": "string", "type": "service | database | api | infra | unknown", "description": "string"}],
  "rules": [{
    "policy": "string",
    "rule_type": "requirement | prohibition | exception | workflow",
    "applies_to": ["string"],
    "checkable": true,
    "check_hint": "string",
    "severity": "low | medium | high"
  }],
  "tables": [{"title": "string", "summary": "string"}],
  "images": [{"description": "string", "meaning": "string"}],
  "confidence": 0.0
}

Use doc_id: {{DOC_ID}}
"""


# -----------------------------------------------------------------------------
# Gemini
# -----------------------------------------------------------------------------


def _run_llm_router_sync(coro: Any) -> Any:
    """Run an async llm_router coroutine from synchronous context."""
    import asyncio

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(asyncio.run, coro)
                return future.result(timeout=300)
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


def gemini_extract_document(normalized_input: dict[str, Any]) -> dict[str, Any]:
    """
    Multimodal extraction for PDFs and images using the ai_runtime llm_router.

    Routes through the ``context_vision`` alias (vision-capable model via LiteLLM proxy).
    Expects ``normalized_input`` to include ``file_path`` and ``file_type``.
    """
    from ai_runtime import llm_router
    from ai_runtime.schemas import LLMCallMetadata

    path = normalized_input["file_path"]
    file_type = normalized_input.get("file_type") or detect_file_type(path)
    doc_id = normalized_input.get("doc_id") or _stable_doc_id(path)

    prompt_text = GEMINI_MULTIMODAL_PROMPT.replace("{{DOC_ID}}", doc_id)

    user_content: list[dict[str, Any]] = []

    if file_type == "pdf":
        with open(path, "rb") as f:
            b64 = base64.standard_b64encode(f.read()).decode("ascii")
        user_content.append({
            "type": "text",
            "text": f"[PDF DOCUMENT attached as base64 for OCR extraction]\n\n{prompt_text}",
        })
        user_content.append({
            "type": "image_url",
            "image_url": {"url": f"data:application/pdf;base64,{b64}"},
        })
    elif file_type == "image":
        mime, _ = mimetypes.guess_type(path)
        media_type = mime or "image/png"
        with open(path, "rb") as f:
            b64 = base64.standard_b64encode(f.read()).decode("ascii")
        user_content.append({"type": "text", "text": prompt_text})
        user_content.append({
            "type": "image_url",
            "image_url": {"url": f"data:{media_type};base64,{b64}"},
        })
    else:
        raise ValueError(f"gemini_extract_document unsupported file_type={file_type}")

    messages = [{"role": "user", "content": user_content}]
    metadata = LLMCallMetadata(
        feature_name="context_pack_builder",
        agent_key="context_vision",
        pipeline_stage="document_extraction",
        purpose=f"Multimodal OCR extraction for {file_type} document",
    )

    try:
        response = _run_llm_router_sync(
            llm_router.chat(alias="context_vision", messages=messages, metadata=metadata)
        )
        text = response.content
    except Exception as e:
        raise RuntimeError(f"LLM vision extraction failed: {e}") from e

    try:
        return _safe_json_loads(text)
    except ValueError as e:
        raise RuntimeError(f"Vision model returned non-JSON or invalid payload: {e}") from e


def extract_from_structured_content(normalized_input: dict[str, Any]) -> dict[str, Any]:
    """
    Structured-path extraction using the ai_runtime llm_router context_extraction alias.

    Kept separate from ``gemini_extract_document`` so the alias can be swapped independently.
    """
    from ai_runtime import llm_router
    from ai_runtime.schemas import LLMCallMetadata

    doc_id = normalized_input.get("doc_id", "")
    raw = normalized_input.get("raw_text") or ""
    blocks = normalized_input.get("structured_blocks") or []
    serialized_blocks = json.dumps(blocks, ensure_ascii=False)[:120_000]
    source = f"{raw[:200_000]}\n\n--- STRUCTURED_BLOCKS_JSON ---\n{serialized_blocks}"
    prompt = GEMINI_STRUCTURED_TEXT_PROMPT.replace("{{DOC_ID}}", doc_id).replace("{{SOURCE_TEXT}}", source)

    messages = [{"role": "user", "content": prompt}]
    metadata = LLMCallMetadata(
        feature_name="context_pack_builder",
        agent_key="context_extraction",
        pipeline_stage="structured_extraction",
        purpose="Structured text extraction from deterministic document parse",
    )

    try:
        response = _run_llm_router_sync(
            llm_router.chat(alias="context_extraction", messages=messages, metadata=metadata)
        )
        text = response.content
    except Exception as e:
        raise RuntimeError(f"LLM structured extraction failed: {e}") from e

    try:
        return _safe_json_loads(text)
    except ValueError as e:
        raise RuntimeError(f"Structured extraction returned invalid JSON: {e}") from e


def _response_text(response: Any) -> str:
    """Kept for backward compatibility with any callers."""
    if hasattr(response, "content"):
        return str(response.content)
    if not getattr(response, "candidates", None):
        raise RuntimeError("Empty response (no candidates)")
    parts = response.candidates[0].content.parts
    return "".join(getattr(p, "text", "") or "" for p in parts).strip()


# -----------------------------------------------------------------------------
# Anthropic fallback
# -----------------------------------------------------------------------------


def anthropic_agent_extract(raw_or_normalized_input: dict[str, Any]) -> dict[str, Any]:
    """
    Fallback agent for unstructured content, parser failures, or low-confidence paths.

    Routes through ai_runtime llm_router using the ``context_fallback`` alias.
    Accepts normalized dicts (with optional ``file_path`` / ``raw_text``) and optional
    ``prior_extraction`` / error fields. Uses PDF or image blocks when text is thin.
    """
    from ai_runtime import llm_router
    from ai_runtime.schemas import LLMCallMetadata

    path = raw_or_normalized_input.get("file_path")
    doc_id = raw_or_normalized_input.get("doc_id") or (_stable_doc_id(path) if path else str(uuid.uuid4()))
    file_type = raw_or_normalized_input.get("file_type")
    if path and not file_type:
        file_type = detect_file_type(path)

    prompt = ANTHROPIC_FALLBACK_PROMPT.replace("{{DOC_ID}}", doc_id)
    meta = {k: v for k, v in raw_or_normalized_input.items() if k not in ("file_path",)}
    meta_json = json.dumps(meta, ensure_ascii=False, default=str)[:200_000]

    user_content: list[dict[str, Any]] = []

    if path and os.path.isfile(path) and file_type == "pdf":
        with open(path, "rb") as f:
            b64 = base64.standard_b64encode(f.read()).decode("ascii")
        user_content.append({
            "type": "image_url",
            "image_url": {"url": f"data:application/pdf;base64,{b64}"},
        })
    elif path and os.path.isfile(path) and file_type == "image":
        mime, _ = mimetypes.guess_type(path)
        media_type = mime or "image/png"
        with open(path, "rb") as f:
            b64 = base64.standard_b64encode(f.read()).decode("ascii")
        user_content.append({
            "type": "image_url",
            "image_url": {"url": f"data:{media_type};base64,{b64}"},
        })

    user_content.append({
        "type": "text",
        "text": prompt + "\n\n--- CONTEXT_JSON ---\n" + meta_json,
    })

    messages = [{"role": "user", "content": user_content}]
    metadata = LLMCallMetadata(
        feature_name="context_pack_builder",
        agent_key="context_fallback",
        pipeline_stage="fallback_extraction",
        purpose=f"Fallback extraction for {file_type or 'unknown'} document",
    )

    try:
        response = _run_llm_router_sync(
            llm_router.chat(alias="context_fallback", messages=messages, metadata=metadata)
        )
        text = response.content
    except Exception as e:
        raise RuntimeError(f"LLM fallback extraction failed: {e}") from e

    try:
        return _safe_json_loads(text)
    except ValueError as e:
        raise RuntimeError(f"LLM fallback returned invalid JSON: {e}") from e


# -----------------------------------------------------------------------------
# Validation
# -----------------------------------------------------------------------------


def validate_document_context(doc_context: dict[str, Any]) -> dict[str, Any]:
    """
    Ensure required keys exist; coerce lists and defaults. Returns a new dict.
    """
    out = dict(doc_context)
    out.setdefault("doc_id", "")
    out.setdefault("title", "")
    out.setdefault("doc_type", "")
    out.setdefault("category", "other")

    summary = out.get("summary") if isinstance(out.get("summary"), dict) else {}
    summary.setdefault("purpose", "")
    summary.setdefault("domains", [])
    summary.setdefault("audience", [])
    out["summary"] = summary

    for key in ("sections", "definitions", "systems", "rules", "tables", "images"):
        val = out.get(key)
        out[key] = list(val) if isinstance(val, list) else []

    if "confidence" not in out or out["confidence"] is None:
        out["confidence"] = 0.0
    else:
        try:
            out["confidence"] = float(out["confidence"])
        except (TypeError, ValueError):
            out["confidence"] = 0.0

    return out


# -----------------------------------------------------------------------------
# Single-doc pipeline
# -----------------------------------------------------------------------------


def _extraction_is_weak(doc: dict[str, Any]) -> bool:
    """Heuristic: empty sections/rules/definitions and low confidence."""
    if doc.get("confidence", 0) < 0.6:
        return True
    if doc.get("confidence", 0) >= 0.6:
        nonempty = any(
            [
                doc.get("sections"),
                doc.get("rules"),
                doc.get("definitions"),
                doc.get("systems"),
            ]
        )
        if not nonempty:
            return True
    return False


def _process_pdf_document(
    file_path: str,
    source_meta: dict[str, Any],
    doc_id: str,
) -> dict[str, Any]:
    """
    PDF pipeline: parse text → structured Gemini; if text insufficient or API fails,
    Gemini PDF OCR; Anthropic for weak or highly unstructured extractions.
    """
    normalized: dict[str, Any] | None = None
    try:
        normalized = normalize_file(file_path)
    except Exception as e:
        logger.warning("PDF text extraction failed (%s); will use Gemini OCR on the file.", e)

    minimal = _minimal_normalized_for_visual(file_path)
    minimal["file_type"] = "pdf"

    ctx: dict[str, Any] | None = None
    use_gemini_ocr = normalized is None or pdf_needs_gemini_ocr(normalized)

    if use_gemini_ocr:
        try:
            ctx = gemini_extract_document(minimal)
        except Exception as e:
            logger.warning("Gemini PDF OCR failed (%s); trying Anthropic with PDF.", e)
            payload: dict[str, Any] = {**minimal, "gemini_error": str(e)}
            if normalized is not None:
                payload["parsed_pdf_preview"] = (normalized.get("raw_text") or "")[:50_000]
            ctx = anthropic_agent_extract(payload)
    else:
        assert normalized is not None
        try:
            ctx = extract_from_structured_content(normalized)
        except Exception as e:
            logger.warning("Gemini structured extraction on PDF text failed (%s); trying Gemini OCR.", e)
            try:
                ctx = gemini_extract_document(minimal)
            except Exception as e2:
                logger.warning("Gemini OCR fallback failed (%s); trying Anthropic.", e2)
                ctx = anthropic_agent_extract(
                    {
                        **normalized,
                        "gemini_structured_error": str(e),
                        "gemini_ocr_error": str(e2),
                    }
                )

    if ctx is not None and _pdf_extraction_needs_anthropic(ctx, normalized):
        logger.info("PDF extraction weak or unstructured vs source; invoking Anthropic.")
        try:
            base: dict[str, Any] = dict(normalized) if normalized is not None else dict(minimal)
            ctx = anthropic_agent_extract({**base, "prior_extraction": ctx})
        except Exception as e:
            logger.warning("Anthropic PDF refinement failed (%s); keeping prior extraction.", e)

    if ctx is None:
        raise RuntimeError("PDF extraction failed with no result")

    ctx = validate_document_context(ctx)
    if ctx.get("doc_id") in ("", None):
        ctx["doc_id"] = doc_id
    return {**ctx, "source": source_meta}


def process_single_document(file_path: str) -> dict[str, Any]:
    """
    Full per-file pipeline with routing, fallbacks, and validation.

    Returns validated extraction plus ``source`` metadata.
    """
    if not os.path.isfile(file_path):
        raise FileNotFoundError(file_path)

    file_type = detect_file_type(file_path)
    doc_id = _stable_doc_id(file_path)
    file_name = os.path.basename(file_path)
    source_meta = {
        "source_path": os.path.abspath(file_path),
        "file_name": file_name,
        "file_type": file_type,
    }

    if file_type == "pdf":
        return _process_pdf_document(file_path, source_meta, doc_id)

    ctx: dict[str, Any] | None = None

    if needs_ocr(file_path, file_type):
        normalized = _minimal_normalized_for_visual(file_path)
        try:
            ctx = gemini_extract_document(normalized)
        except Exception as e:
            logger.warning("Gemini OCR path failed (%s); trying Anthropic.", e)
            ctx = anthropic_agent_extract({**normalized, "gemini_error": str(e)})
    else:
        normalized: dict[str, Any] | None = None
        try:
            normalized = normalize_file(file_path)
        except Exception as e:
            logger.warning("Deterministic normalize failed (%s); Anthropic fallback.", e)
            ctx = anthropic_agent_extract(
                {
                    "doc_id": doc_id,
                    "file_name": file_name,
                    "file_path": os.path.abspath(file_path),
                    "file_type": file_type,
                    "parse_error": str(e),
                }
            )
        if ctx is None and normalized is not None:
            try:
                ctx = extract_from_structured_content(normalized)
            except Exception as e:
                logger.warning("Structured Gemini extraction failed (%s); Anthropic fallback.", e)
                ctx = anthropic_agent_extract({**normalized, "gemini_error": str(e)})

            if ctx is not None and _extraction_is_weak(ctx):
                logger.info("Low confidence or weak extraction; invoking Anthropic fallback.")
                try:
                    ctx = anthropic_agent_extract({**normalized, "prior_extraction": ctx})
                except Exception as e:
                    logger.warning("Anthropic fallback failed (%s); keeping prior extraction.", e)

    if ctx is None:
        raise RuntimeError("Extraction failed with no result")

    ctx = validate_document_context(ctx)
    if ctx.get("doc_id") in ("", None):
        ctx["doc_id"] = doc_id

    return {
        **ctx,
        "source": source_meta,
    }


# -----------------------------------------------------------------------------
# Merge + export
# -----------------------------------------------------------------------------


def _dedupe_rules(rules: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen_set: set[str] = set()
    for r in rules:
        key = (r.get("policy") or "").strip().lower()
        if not key or key in seen_set:
            continue
        seen_set.add(key)
        out.append(r)
    return out


def _dedupe_by_key(items: Iterable[dict[str, Any]], key_name: str) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for it in items:
        key = (it.get(key_name) or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def merge_org_context(org_id: str, doc_contexts: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge per-document extractions into one org-wide pack with deduplication."""
    generated_at = datetime.now(timezone.utc).isoformat()
    documents: list[dict[str, Any]] = []
    definitions: list[dict[str, Any]] = []
    systems: list[dict[str, Any]] = []
    rules: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    low_conf: list[str] = []
    domain_counts: dict[str, int] = {}

    for doc in doc_contexts:
        src = doc.get("source") or {}
        fname = src.get("file_name", doc.get("title", "unknown"))
        documents.append(
            {
                "doc_id": doc.get("doc_id"),
                "title": doc.get("title"),
                "category": doc.get("category"),
                "confidence": doc.get("confidence", 0.0),
                "source": src,
            }
        )
        if float(doc.get("confidence", 0.0) or 0.0) < 0.6:
            low_conf.append(fname)

        definitions.extend(doc.get("definitions") or [])
        systems.extend(doc.get("systems") or [])
        rules.extend(doc.get("rules") or [])
        tables.extend(doc.get("tables") or [])
        images.extend(doc.get("images") or [])

        summary = doc.get("summary") or {}
        for d in summary.get("domains") or []:
            if isinstance(d, str) and d.strip():
                domain_counts[d.strip()] = domain_counts.get(d.strip(), 0) + 1

    top_domains = sorted(domain_counts.keys(), key=lambda k: domain_counts[k], reverse=True)[:15]

    pack = {
        "org_id": org_id,
        "generated_at": generated_at,
        "summary": {
            "what_this_pack_is": "A normalized organization-wide context file built from uploaded documents.",
            "top_domains": top_domains,
        },
        "documents": documents,
        "definitions": _dedupe_by_key(definitions, "term"),
        "systems": _dedupe_by_key(systems, "name"),
        "rules": _dedupe_rules(rules),
        "tables": tables,
        "images": images,
        "quality": {
            "low_confidence_files": sorted(set(low_conf)),
            "requires_human_review": bool(low_conf),
        },
    }
    return pack


def export_context_pack(org_context: dict[str, Any], output_path: str) -> None:
    """Write pretty JSON to ``output_path``."""
    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(_json_dumps_pretty(org_context))


def build_org_context_pack(org_id: str, file_paths: list[str], output_path: str) -> dict[str, Any]:
    """
    Process all files, merge, export JSON, return the merged pack.
    """
    logger.info("Building context pack for org_id=%s (%d files)", org_id, len(file_paths))
    contexts: list[dict[str, Any]] = []
    for p in file_paths:
        try:
            logger.info("Processing %s", p)
            contexts.append(process_single_document(p))
        except Exception as e:
            logger.error("Failed to process %s: %s", p, e)
            abs_p = os.path.abspath(p) if p else ""
            err_doc = validate_document_context(
                {
                    "doc_id": _stable_doc_id(p) if p and os.path.isfile(p) else str(uuid.uuid4()),
                    "title": os.path.basename(p) if p else "unknown",
                    "doc_type": "error",
                    "category": "other",
                    "summary": {"purpose": "", "domains": [], "audience": []},
                    "sections": [],
                    "definitions": [],
                    "systems": [],
                    "rules": [],
                    "tables": [],
                    "images": [],
                    "confidence": 0.0,
                }
            )
            err_doc["source"] = {
                "source_path": abs_p,
                "file_name": os.path.basename(p) if p else "",
                "file_type": detect_file_type(p) if p else "unknown",
                "error": str(e),
            }
            contexts.append(err_doc)

    merged = merge_org_context(org_id, contexts)
    export_context_pack(merged, output_path)
    logger.info("Wrote context pack to %s", output_path)
    return merged


# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------

if __name__ == "__main__":
    files = [
        "data/sample1.pdf",
        "data/sample2.docx",
        "data/sample3.xlsx",
    ]
    build_org_context_pack(
        org_id="org_demo",
        file_paths=files,
        output_path="org_context_pack.json",
    )


# -----------------------------------------------------------------------------
# Required pip installs
# -----------------------------------------------------------------------------
#
# pip install python-dotenv pandas openpyxl python-docx python-pptx pypdf requests anthropic google-generativeai Pillow
#
