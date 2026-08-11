"""
Deterministic threat-finding aggregation for Stage 3 (Threat Modeler).

Sub-agents are prompted to emit threat_candidate.v1 JSON, but often finish with
prose summaries. This module extracts structured findings from sub-agent outputs
and merges them into threat_model.json so recall is not lost during supervisor
LLM aggregation.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

THREAT_SUB_AGENT_KEYS: frozenset[str] = frozenset(
    {
        "untrusted_input_flow",
        "authorization_invariant",
        "integrity_boundary",
        "runtime_exposure",
        "state_machine",
        "dangerous_capability",
        "ai_surface",
    }
)

_SEVERITY_RANK: dict[str, int] = {
    "critical": 5,
    "high": 4,
    "medium": 3,
    "low": 2,
    "info": 1,
    "informational": 1,
}


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_severity(finding: dict[str, Any]) -> str:
    raw = finding.get("severity") or finding.get("severity_raw") or finding.get("severity_label") or "medium"
    return str(raw).strip().lower() or "medium"


def normalize_finding(finding: dict[str, Any], source_agent: str | None = None) -> dict[str, Any]:
    """Normalize a sub-agent finding to the threat_model.json field shape."""
    out = dict(finding)
    out["severity"] = _normalize_severity(out)
    if "severity_raw" not in out:
        out["severity_raw"] = out["severity"]
    if source_agent and "source_agent" not in out:
        out["source_agent"] = source_agent
    return out


def _json_candidates_from_text(text: str) -> list[str]:
    """Return JSON object/array substrings worth parsing from free-form agent text."""
    if not text or not text.strip():
        return []

    candidates: list[str] = [text.strip()]

    for block in re.findall(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE):
        block = block.strip()
        if block:
            candidates.append(block)

    # Greedy object/array spans (last message may embed JSON mid-prose).
    for match in re.finditer(r"(\{[\s\S]*\}|\[[\s\S]*\])", text):
        candidates.append(match.group(1))

    return candidates


def extract_findings_from_text(text: str, agent_key: str = "") -> list[dict[str, Any]]:
    """Extract threat_candidate findings from sub-agent response text."""
    if not text or not text.strip():
        return []

    for candidate in _json_candidates_from_text(text):
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue

        if isinstance(parsed, list):
            findings = [f for f in parsed if isinstance(f, dict)]
        elif isinstance(parsed, dict):
            if parsed.get("schema_version") == "threat_candidate.v1" and isinstance(parsed.get("findings"), list):
                findings = [f for f in parsed["findings"] if isinstance(f, dict)]
            elif isinstance(parsed.get("findings"), list):
                findings = [f for f in parsed["findings"] if isinstance(f, dict)]
            elif parsed.get("title") and parsed.get("file_path"):
                findings = [parsed]
            else:
                findings = []
        else:
            findings = []

        if findings:
            normalized = [normalize_finding(f, source_agent=agent_key or None) for f in findings]
            logger.info(
                "Extracted %d finding(s) from sub-agent %s text (len=%d)",
                len(normalized),
                agent_key or "?",
                len(text),
            )
            return normalized

    if agent_key:
        logger.warning(
            "Sub-agent %s returned no parseable threat_candidate JSON (len=%d)",
            agent_key,
            len(text),
        )
    return []


def extract_findings_from_messages(
    messages: list[dict[str, Any]],
    agent_key: str = "",
) -> list[dict[str, Any]]:
    """Scan all assistant messages (newest first) for embedded threat_candidate JSON."""
    for msg in reversed(messages):
        if msg.get("role") != "assistant":
            continue
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        findings = extract_findings_from_text(content, agent_key=agent_key)
        if findings:
            return findings
    return []


def deduplicate_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge duplicates by normalized title; keep highest severity."""
    seen: dict[str, dict[str, Any]] = {}
    for finding in findings:
        title = str(finding.get("title") or "").strip().lower()
        file_path = str(finding.get("file_path") or "").strip().lower()
        line = str(finding.get("line") or "")
        key = title or f"{file_path}:{line}:{finding.get('category', '')}"
        if key not in seen:
            seen[key] = finding
            continue
        existing_rank = _SEVERITY_RANK.get(_normalize_severity(seen[key]), 0)
        new_rank = _SEVERITY_RANK.get(_normalize_severity(finding), 0)
        if new_rank > existing_rank:
            seen[key] = finding
    return list(seen.values())


def sort_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        findings,
        key=lambda f: (
            -_SEVERITY_RANK.get(_normalize_severity(f), 0),
            str(f.get("category") or ""),
            str(f.get("file_path") or ""),
            int(f.get("line") or 0),
        ),
    )


def aggregate_sub_agent_findings(
    sub_results: dict[str, str],
    *,
    sub_messages: dict[str, list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """Union findings from all sub-agent outputs."""
    all_findings: list[dict[str, Any]] = []
    sub_messages = sub_messages or {}

    for agent_key, text in sub_results.items():
        findings = extract_findings_from_text(text, agent_key=agent_key)
        if not findings:
            findings = extract_findings_from_messages(
                sub_messages.get(agent_key, []),
                agent_key=agent_key,
            )
        all_findings.extend(findings)

    return sort_findings(deduplicate_findings(all_findings))


def merge_threat_model_findings(
    existing: dict[str, Any] | None,
    sub_agent_findings: list[dict[str, Any]],
    repositories: list[str],
) -> dict[str, Any]:
    """Merge programmatic sub-agent findings with supervisor-saved threat_model.json."""
    base_findings: list[dict[str, Any]] = []
    metadata: dict[str, Any] = {}

    if existing:
        metadata = dict(existing.get("metadata") or {})
        raw = existing.get("findings") or []
        if isinstance(raw, list):
            base_findings = [normalize_finding(f) for f in raw if isinstance(f, dict)]

    combined = deduplicate_findings([*base_findings, *sub_agent_findings])
    combined = sort_findings(combined)

    if not metadata.get("generated_at"):
        metadata["generated_at"] = _utc_iso()
    if repositories and not metadata.get("repositories"):
        metadata["repositories"] = repositories
    metadata["total_findings"] = len(combined)
    metadata["aggregation"] = {
        "supervisor_findings": len(base_findings),
        "sub_agent_findings": len(sub_agent_findings),
        "merged_total": len(combined),
    }

    return {"metadata": metadata, "findings": combined}


def augment_threat_model_from_sub_results(
    threat_model_path: Path,
    sub_results: dict[str, str],
    repositories: list[str],
    *,
    sub_messages: dict[str, list[dict[str, Any]]] | None = None,
) -> bool:
    """
    Merge sub-agent findings into threat_model.json when programmatic extraction
    yields more findings than the supervisor saved alone.

    Returns True if the file was updated.
    """
    if not sub_results:
        return False

    sub_findings = aggregate_sub_agent_findings(sub_results, sub_messages=sub_messages)
    if not sub_findings:
        logger.info(
            "No parseable sub-agent findings to merge into %s (sub_agents=%s)",
            threat_model_path,
            list(sub_results.keys()),
        )
        return False

    existing: dict[str, Any] | None = None
    if threat_model_path.is_file():
        try:
            with open(threat_model_path, encoding="utf-8") as fh:
                existing = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Could not read %s for merge: %s", threat_model_path, exc)

    existing_count = len((existing or {}).get("findings") or [])
    merged = merge_threat_model_findings(existing, sub_findings, repositories)
    merged_count = len(merged.get("findings") or [])

    if merged_count <= existing_count:
        logger.info(
            "Threat model merge skipped: existing=%d merged=%d sub_agent_extracted=%d path=%s",
            existing_count,
            merged_count,
            len(sub_findings),
            threat_model_path,
        )
        return False

    threat_model_path.parent.mkdir(parents=True, exist_ok=True)
    with open(threat_model_path, "w", encoding="utf-8") as fh:
        json.dump(merged, fh, indent=2, ensure_ascii=False)

    logger.info(
        "Threat model augmented from sub-agent JSON: %d → %d findings (%d from sub-agents) path=%s",
        existing_count,
        merged_count,
        len(sub_findings),
        threat_model_path,
    )
    return True
