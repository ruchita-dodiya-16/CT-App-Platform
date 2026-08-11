"""
Optional bridge to ``backend/ai_engine/context_pack_builder.py`` org context pack JSON.

Use when org documents were already processed into ``org_context_pack.json``; map
pack content into distiller ``documents`` payloads.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def documents_from_context_pack_json(path: str | Path) -> list[dict[str, Any]]:
    """
    Build synthetic document dicts from a merged context pack.

    Each document summary and rules snippet becomes one ``{"name", "content"}`` entry.
    """
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(p)
    with open(p, encoding="utf-8") as f:
        pack = json.load(f)
    docs_out: list[dict[str, Any]] = []
    for d in pack.get("documents") or []:
        title = d.get("title") or "document"
        parts = [f"Title: {title}", f"Category: {d.get('category')}", f"Confidence: {d.get('confidence')}"]
        docs_out.append({"name": str(title), "content": "\n".join(parts)})
    rules_block = json.dumps(pack.get("rules") or [], indent=2)[:80_000]
    if rules_block and rules_block != "[]":
        docs_out.append(
            {
                "name": "context_pack.rules",
                "content": "--- Extracted rules from context pack ---\n" + rules_block,
            }
        )
    defs = pack.get("definitions") or []
    if defs:
        docs_out.append(
            {
                "name": "context_pack.definitions",
                "content": json.dumps(defs, indent=2)[:80_000],
            }
        )
    return docs_out
