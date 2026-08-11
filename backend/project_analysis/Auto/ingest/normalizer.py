"""Top-level ingest API — format detection, parsing, and engine adaptation.

Usage::

    from project_analysis.Auto.ingest import parse_findings, to_engine_finding

    findings = parse_findings(Path("semgrep.sarif"), repo="myorg/api")
    engine_dicts = [to_engine_finding(f) for f in findings]
    engine.run({"findings": engine_dicts})
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from project_analysis.Auto.ingest.errors import IngestError, ParseError
from project_analysis.Auto.ingest.models import UnifiedFinding
from project_analysis.Auto.ingest.parsers.osv_parser import OsvParser
from project_analysis.Auto.ingest.parsers.sarif_parser import SarifParser
from project_analysis.Auto.ingest.parsers.threat_model_parser import ThreatModelParser

logger = logging.getLogger(__name__)

_sarif = SarifParser()
_osv = OsvParser()
_threat_model = ThreatModelParser()

_FORMAT_PARSERS = [
    ("sarif", _sarif),
    ("osv", _osv),
    ("threat_model", _threat_model),
]


def _detect_format(data: dict[str, Any]) -> str | None:
    """Auto-detect the input format from the payload structure."""
    if _sarif.can_parse(data):
        return "sarif"
    if _osv.can_parse(data):
        return "osv"
    if _threat_model.can_parse(data):
        return "threat_model"
    return None


def parse_findings_from_dict(
    data: dict[str, Any],
    *,
    source_hint: str = "",
    repo: str = "",
    commit_sha: str = "",
) -> list[UnifiedFinding]:
    """Parse an already-loaded dict into unified findings.

    If *source_hint* is provided (``sarif``, ``osv``, ``threat_model``),
    uses that parser directly.  Otherwise auto-detects from the data shape.
    """
    if source_hint:
        parser = _get_parser(source_hint)
        if parser is None:
            raise IngestError(
                source=source_hint,
                message=f"Unknown source_hint '{source_hint}'. Expected: sarif, osv, threat_model.",
            )
        return parser.parse(data, repo=repo, commit_sha=commit_sha)

    fmt = _detect_format(data)
    if fmt is None:
        raise IngestError(
            source="auto_detect",
            message="Cannot detect input format. Provide source_hint or use a supported format.",
            detail={"top_keys": list(data.keys())[:10]},
        )

    parser = _get_parser(fmt)
    assert parser is not None
    return parser.parse(data, repo=repo, commit_sha=commit_sha)


def parse_findings(
    input_path: Path,
    *,
    source_hint: str = "",
    repo: str = "",
    commit_sha: str = "",
) -> list[UnifiedFinding]:
    """Parse a file on disk into unified findings.

    Accepts SARIF (``.sarif``, ``.sarif.json``), OSV JSON, or internal
    threat-model JSON.  Auto-detects format unless *source_hint* is given.
    """
    path = Path(input_path)
    if not path.is_file():
        raise IngestError(
            source=source_hint or "file",
            path=str(path),
            message="File not found.",
        )

    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise IngestError(
            source=source_hint or "file",
            path=str(path),
            message=f"Cannot read file: {exc}",
        ) from exc

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ParseError(
            source=source_hint or "file",
            path=str(path),
            message=f"Invalid JSON: {exc}",
            line=exc.lineno,
            column=exc.colno,
        ) from exc

    if not isinstance(data, dict):
        raise ParseError(
            source=source_hint or "file",
            path=str(path),
            message="Expected a JSON object at top level, got " + type(data).__name__,
        )

    # Infer hint from file extension if not provided
    if not source_hint:
        source_hint = _hint_from_path(path)

    return parse_findings_from_dict(data, source_hint=source_hint, repo=repo, commit_sha=commit_sha)


def to_engine_finding(finding: UnifiedFinding) -> dict[str, Any]:
    """Convert a ``UnifiedFinding`` to the raw dict shape the existing
    ``AutoFixEngine`` expects.

    The engine reads fields like ``id``, ``title``, ``severity``,
    ``threat_description``, ``locations``, and optional ``archetype`` /
    ``category``.  This adapter produces that shape so the engine works
    without any modifications.
    """
    location: dict[str, Any] = {}
    if finding.file_path:
        location["file"] = finding.file_path
    if finding.repo:
        location["repo"] = finding.repo
    lines: dict[str, int] = {}
    if finding.start_line is not None:
        lines["start"] = finding.start_line
    if finding.end_line is not None:
        lines["end"] = finding.end_line
    if lines:
        location["lines"] = lines

    # If we have the original threat-model dict, return it directly
    # to guarantee zero behavioral change for the existing engine path.
    if finding.source_format == "threat_model" and finding.raw:
        out = dict(finding.raw)
        if "id" not in out:
            out["id"] = finding.rule_id or finding.id
        return out

    return {
        "id": finding.rule_id or finding.id,
        "title": finding.title,
        "severity": finding.normalized_severity,
        "threat_description": finding.description,
        "description": finding.description,
        "fix": "",
        "locations": [location] if location else [],
        "archetype": next((t for t in finding.tags if t), ""),
        "category": finding.source,
        "_unified_finding_id": finding.id,
        "_source": finding.source,
        "_source_format": finding.source_format,
        "_cve_id": finding.cve_id,
        "_osv_id": finding.osv_id,
        "_ghsa_id": finding.ghsa_id,
        "_package_name": finding.package_name,
        "_package_version": finding.package_version,
    }


def _get_parser(fmt: str) -> Any | None:
    for name, parser in _FORMAT_PARSERS:
        if name == fmt:
            return parser
    return None


def _hint_from_path(path: Path) -> str:
    name = path.name.lower()
    if name.endswith(".sarif") or name.endswith(".sarif.json"):
        return "sarif"
    if "osv" in name:
        return "osv"
    return ""
