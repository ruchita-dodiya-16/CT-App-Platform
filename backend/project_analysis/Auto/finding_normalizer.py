"""Normalize heterogeneous finding dicts for AutoFix LLM agents.

Maps Project Analysis / Threat Model / SARIF field aliases into a stable
shape so Patch Agent and Simulation Agent never receive ``finding=unknown``
when source data exists.
"""

from __future__ import annotations

import re
from typing import Any


def _first_str(*values: Any) -> str:
    for v in values:
        if v is None:
            continue
        s = str(v).strip()
        if s:
            return s
    return ""


def _collect_categories(finding: dict[str, Any]) -> list[str]:
    cats: list[str] = []
    raw = finding.get("categories")
    if isinstance(raw, list):
        cats.extend(str(c).strip() for c in raw if c)
    single = _first_str(finding.get("category"), finding.get("threat_type"), finding.get("archetype"), finding.get("type"))
    if single and single not in cats:
        cats.insert(0, single)
    return cats


def _collect_file_paths(finding: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    for key in ("file_path", "path", "file"):
        p = _first_str(finding.get(key))
        if p and p not in paths:
            paths.append(p)

    evidence = finding.get("evidence")
    if isinstance(evidence, dict):
        for key in ("file", "file_path", "path"):
            p = _first_str(evidence.get(key))
            if p and p not in paths:
                paths.append(p)

    for loc in finding.get("locations") or []:
        if not isinstance(loc, dict):
            continue
        p = _first_str(loc.get("file"), loc.get("path"), loc.get("uri"))
        if p and p not in paths:
            paths.append(p)

    return paths


def _line_from_location(loc: dict[str, Any]) -> int | None:
    for key in ("line", "start_line", "startLine"):
        try:
            val = int(loc.get(key) or 0)
            if val > 0:
                return val
        except (TypeError, ValueError):
            pass
    lines_hint = str(loc.get("lines") or loc.get("line_range") or "").strip()
    m = re.match(r"(\d+)", lines_hint)
    if m:
        return int(m.group(1))
    return None


def normalize_finding_for_autofix(finding: dict[str, Any], *, index: int | None = None) -> dict[str, Any]:
    """Return a copy enriched with stable AutoFix fields. Never mutates input."""
    src = dict(finding or {})
    out: dict[str, Any] = dict(src)

    fid = _first_str(src.get("id"), src.get("finding_id"))
    if not fid and index is not None:
        fid = f"finding_{index + 1}"
    if fid:
        out["id"] = fid
        out["finding_id"] = fid

    categories = _collect_categories(src)
    if categories:
        out["categories"] = categories
        out.setdefault("category", categories[0])

    paths = _collect_file_paths(src)
    if paths:
        out.setdefault("file_path", paths[0])
        out.setdefault("path", paths[0])
        out["affected_files"] = list(dict.fromkeys([*paths, *(out.get("affected_files") or [])]))

    locations = list(out.get("locations") or [])
    if not locations and paths:
        line = None
        for key in ("line", "line_number", "start_line"):
            try:
                line = int(src.get(key) or 0) or None
            except (TypeError, ValueError):
                pass
            if line:
                break
        locations = [{"file": paths[0], **({"line": line} if line else {})}]
        out["locations"] = locations
    else:
        enriched_locs: list[dict[str, Any]] = []
        for loc in locations:
            if not isinstance(loc, dict):
                continue
            el = dict(loc)
            if not _first_str(el.get("file"), el.get("path")) and paths:
                el["file"] = paths[0]
            ln = _line_from_location(el)
            if ln and "line" not in el:
                el["line"] = ln
            enriched_locs.append(el)
        if enriched_locs:
            out["locations"] = enriched_locs

    out["title"] = _first_str(src.get("title"), src.get("name"), out.get("category"), "Security finding")
    out["threat_type"] = _first_str(
        src.get("threat_type"), src.get("archetype"), src.get("type"), out.get("category")
    )
    out["description"] = _first_str(
        src.get("description"), src.get("threat_description"), src.get("summary")
    )
    out["severity"] = _first_str(src.get("severity"), "medium")
    out["evidence"] = src.get("evidence") if src.get("evidence") is not None else ""
    out["fix"] = _first_str(
        src.get("fix"),
        src.get("fix_recommendation"),
        src.get("remediation"),
        src.get("expected_secure_behavior"),
    )
    out["execution_path"] = _first_str(src.get("execution_path"), src.get("source_sink_path"))

    if isinstance(src.get("confidence"), (int, float)):
        out["confidence"] = src["confidence"]

    return out


def finding_prompt_block(finding: dict[str, Any]) -> dict[str, Any]:
    """Compact dict for LLM agent prompts."""
    norm = normalize_finding_for_autofix(finding)
    snippets = norm.get("vulnerable_code_snippets") or []
    if not snippets and isinstance(norm.get("evidence"), dict):
        snip = norm["evidence"].get("snippet") or norm["evidence"].get("code")
        if snip:
            snippets = [str(snip)]

    block: dict[str, Any] = {
        "finding_id": norm.get("finding_id") or norm.get("id") or "",
        "title": norm.get("title") or "",
        "threat_type": norm.get("threat_type") or "",
        "categories": norm.get("categories") or [],
        "description": norm.get("description") or "",
        "evidence": norm.get("evidence") or "",
        "severity": norm.get("severity") or "",
        "confidence": norm.get("confidence", ""),
        "execution_path": norm.get("execution_path") or "",
        "expected_secure_behavior": norm.get("fix") or "",
        "affected_files": norm.get("affected_files") or [],
        "file_path": norm.get("file_path") or "",
        "locations": norm.get("locations") or [],
        "vulnerable_code_snippets": snippets,
    }
    if norm.get("cve"):
        block["cve"] = str(norm["cve"])
    return block
