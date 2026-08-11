"""Deterministic static reachability analyzer.

Scans a bounded set of repository source files, attributes import / call /
attribute / config-reference evidence to vulnerable findings, and produces
a hint label per finding. Hints never alter verdict, severity, or finding
membership.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Iterable, Protocol

from services.sca._metrics import emit_metric
from services.sca.models import (
    CONFIDENCE,
    STATIC_REACHABILITY_LABEL,
    PackageFinding,
    StaticReachabilityEvidence,
    StaticReachabilityHint,
)
from services.sca.reachability import javascript as _javascript
from services.sca.reachability import python as _python
from services.sca.reachability.patterns import (
    candidate_names,
    file_kind,
    is_path_ignored,
)

_logger = logging.getLogger(__name__)

DEFAULT_MAX_FILES = int(os.getenv("SCA_REACHABILITY_MAX_FILES", "500"))
DEFAULT_MAX_FILE_BYTES = int(os.getenv("SCA_REACHABILITY_MAX_FILE_BYTES", "200000"))
DEFAULT_MAX_TOTAL_BYTES = int(os.getenv("SCA_REACHABILITY_MAX_TOTAL_BYTES", "5000000"))
MAX_EVIDENCE_PER_FINDING = 20

_LABELS_FOR_METRICS: tuple[STATIC_REACHABILITY_LABEL, ...] = (
    "likely_used",
    "possibly_used",
    "no_static_evidence",
    "analysis_unavailable",
)


@dataclass(frozen=True)
class SourceFile:
    path: str
    content: str


@dataclass(frozen=True)
class ReachabilityAnalysisResult:
    hints: dict[str, StaticReachabilityHint]
    files_scanned: int
    bytes_scanned: int
    truncated: bool
    parser_warnings: list[str]


def finding_key(finding: PackageFinding) -> str:
    return (
        f"{finding.ecosystem}:{finding.name}:"
        f"{finding.resolved_version or finding.requested_specifier or ''}:"
        f"{finding.source_file or ''}"
    )


class ReachabilityAnalyzer(Protocol):
    def analyze(
        self,
        *,
        findings: list[PackageFinding],
        source_files: dict[str, str],
        verify_only: bool = False,
    ) -> ReachabilityAnalysisResult:  # pragma: no cover - protocol declaration
        ...


class DefaultReachabilityAnalyzer:
    def __init__(
        self,
        *,
        max_files: int | None = None,
        max_file_bytes: int | None = None,
        max_total_bytes: int | None = None,
    ) -> None:
        self.max_files = max_files if max_files is not None else DEFAULT_MAX_FILES
        self.max_file_bytes = max_file_bytes if max_file_bytes is not None else DEFAULT_MAX_FILE_BYTES
        self.max_total_bytes = max_total_bytes if max_total_bytes is not None else DEFAULT_MAX_TOTAL_BYTES

    def analyze(
        self,
        *,
        findings: list[PackageFinding],
        source_files: dict[str, str],
        verify_only: bool = False,
    ) -> ReachabilityAnalysisResult:
        started = time.perf_counter()
        result = self._analyze(findings=findings, source_files=source_files or {})
        latency_ms = int((time.perf_counter() - started) * 1000)
        if not verify_only:
            emit_metric("sca_reachability_analysis_total")
            emit_metric("sca_reachability_analysis_latency_ms", value=float(latency_ms))
            emit_metric(
                "sca_reachability_files_scanned",
                value=float(result.files_scanned),
            )
            if result.truncated:
                emit_metric("sca_reachability_truncated_total")
            label_counts: dict[str, int] = {label: 0 for label in _LABELS_FOR_METRICS}
            for hint in result.hints.values():
                label_counts[hint.label] = label_counts.get(hint.label, 0) + 1
            for label, count in label_counts.items():
                if count:
                    emit_metric(
                        "sca_reachability_labels_total",
                        value=float(count),
                        labels={"label": label},
                    )
        _logger.info(
            "sca.reachability.analysis_exit files=%s bytes=%s truncated=%s latency_ms=%s",
            result.files_scanned,
            result.bytes_scanned,
            result.truncated,
            latency_ms,
        )
        return result

    def _analyze(
        self,
        *,
        findings: list[PackageFinding],
        source_files: dict[str, str],
    ) -> ReachabilityAnalysisResult:
        if not findings:
            return ReachabilityAnalysisResult(
                hints={},
                files_scanned=0,
                bytes_scanned=0,
                truncated=False,
                parser_warnings=[],
            )

        candidate_to_keys: dict[str, set[str]] = {}
        finding_meta: dict[str, dict[str, object]] = {}
        for finding in findings:
            key = finding_key(finding)
            finding_meta[key] = {
                "ecosystem": finding.ecosystem,
                "name": finding.name,
            }
            for candidate in candidate_names(finding.ecosystem, finding.name):
                candidate_to_keys.setdefault(candidate, set()).add(key)

        if not source_files:
            hints = {
                key: StaticReachabilityHint(
                    label="analysis_unavailable",
                    confidence="low",
                    evidence=[],
                    analysis_depth="manifest_only",
                    explanation="No source files supplied for static reachability analysis.",
                )
                for key in finding_meta.keys()
            }
            return ReachabilityAnalysisResult(
                hints=hints,
                files_scanned=0,
                bytes_scanned=0,
                truncated=False,
                parser_warnings=[],
            )

        sorted_paths = sorted(source_files.keys())
        truncated = False
        files_scanned = 0
        bytes_scanned = 0
        parser_warnings: list[str] = []
        evidence_by_finding: dict[str, list[StaticReachabilityEvidence]] = {key: [] for key in finding_meta}
        depth_by_finding: dict[str, str] = {key: "manifest_only" for key in finding_meta}

        for path in sorted_paths:
            if is_path_ignored(path):
                continue
            kind = file_kind(path)
            if kind is None:
                continue
            content = source_files.get(path) or ""
            byte_size = len(content.encode("utf-8", errors="replace"))
            if byte_size > self.max_file_bytes:
                truncated = True
                parser_warnings.append(f"reachability_file_too_large:{path}")
                continue
            if files_scanned >= self.max_files:
                truncated = True
                break
            if bytes_scanned + byte_size > self.max_total_bytes:
                truncated = True
                break

            files_scanned += 1
            bytes_scanned += byte_size

            try:
                if kind == "javascript":
                    file_evidence = _javascript.collect_evidence(
                        path=path,
                        content=content,
                        candidate_to_keys=candidate_to_keys,
                    )
                    for key, items in file_evidence.items():
                        evidence_by_finding.setdefault(key, []).extend(items)
                        if items:
                            depth_by_finding[key] = _max_depth(
                                depth_by_finding.get(key, "manifest_only"),
                                _depth_for(items),
                            )
                elif kind == "python":
                    file_evidence = _python.collect_evidence(
                        path=path,
                        content=content,
                        candidate_to_keys=candidate_to_keys,
                        parser_warnings=parser_warnings,
                    )
                    for key, items in file_evidence.items():
                        evidence_by_finding.setdefault(key, []).extend(items)
                        if items:
                            depth_by_finding[key] = _max_depth(
                                depth_by_finding.get(key, "manifest_only"),
                                _depth_for(items),
                            )
                elif kind == "config":
                    file_evidence = _scan_config_file(
                        path=path,
                        content=content,
                        candidate_to_keys=candidate_to_keys,
                    )
                    for key, items in file_evidence.items():
                        evidence_by_finding.setdefault(key, []).extend(items)
            except UnicodeDecodeError:
                parser_warnings.append(f"reachability_encoding_failed:{path}")
                files_scanned -= 1
                bytes_scanned -= byte_size

        hints: dict[str, StaticReachabilityHint] = {}
        for key, meta in finding_meta.items():
            evidence_items = evidence_by_finding.get(key) or []
            evidence_items = sorted(
                evidence_items,
                key=lambda item: (item.file, item.line, item.kind, item.symbol or ""),
            )
            seen: set[tuple[str, int, str, str | None]] = set()
            deduped: list[StaticReachabilityEvidence] = []
            for item in evidence_items:
                identity = (item.file, item.line, item.kind, item.symbol or "")
                if identity in seen:
                    continue
                seen.add(identity)
                deduped.append(item)
                if len(deduped) >= MAX_EVIDENCE_PER_FINDING:
                    break
            label, confidence, explanation = _label_for(deduped, files_scanned > 0, meta=meta)
            depth = depth_by_finding.get(key, "manifest_only")
            if not deduped and label in {"no_static_evidence", "analysis_unavailable"}:
                depth = "manifest_only"
            hints[key] = StaticReachabilityHint(
                label=label,
                confidence=confidence,
                evidence=deduped,
                analysis_depth=depth,  # type: ignore[arg-type]
                explanation=explanation,
            )

        return ReachabilityAnalysisResult(
            hints=hints,
            files_scanned=files_scanned,
            bytes_scanned=bytes_scanned,
            truncated=truncated,
            parser_warnings=sorted(set(parser_warnings)),
        )


def _depth_for(items: Iterable[StaticReachabilityEvidence]) -> str:
    has_call_or_attr = any(item.kind in {"call", "attribute"} for item in items)
    has_import = any(item.kind in {"import", "require", "from_import"} for item in items)
    if has_call_or_attr and has_import:
        return "imports_and_calls"
    if has_import:
        return "imports"
    if has_call_or_attr:
        return "imports_and_calls"
    return "manifest_only"


def _max_depth(left: str, right: str) -> str:
    order = {"manifest_only": 0, "imports": 1, "imports_and_calls": 2}
    return left if order.get(left, 0) >= order.get(right, 0) else right


def _label_for(
    evidence_items: list[StaticReachabilityEvidence],
    files_were_scanned: bool,
    *,
    meta: dict[str, object],
) -> tuple[STATIC_REACHABILITY_LABEL, CONFIDENCE, str]:
    del meta
    has_import = any(item.kind in {"import", "require", "from_import"} for item in evidence_items)
    has_call_or_attr = any(item.kind in {"call", "attribute"} for item in evidence_items)
    has_config = any(item.kind == "config_reference" for item in evidence_items)
    if has_import and has_call_or_attr:
        return (
            "likely_used",
            "high",
            "Static analysis observed both an import/require and call/attribute usage.",
        )
    if has_import or has_config:
        return (
            "possibly_used",
            "medium",
            "Static analysis observed import/require/config evidence but no call/attribute usage.",
        )
    if not files_were_scanned:
        return (
            "analysis_unavailable",
            "low",
            "No supported source files were available for static reachability analysis.",
        )
    return (
        "no_static_evidence",
        "low",
        "Static analysis scanned source files and found no usage evidence.",
    )


def _scan_config_file(
    *,
    path: str,
    content: str,
    candidate_to_keys: dict[str, set[str]],
) -> dict[str, list[StaticReachabilityEvidence]]:
    out: dict[str, list[StaticReachabilityEvidence]] = {}
    if not content:
        return out
    lines = content.splitlines()
    declared: set[str] = set()
    if path.endswith("package.json"):
        try:
            payload = json.loads(content)
        except Exception:
            payload = None
        if isinstance(payload, dict):
            for section in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
                deps = payload.get(section)
                if isinstance(deps, dict):
                    declared.update(str(name) for name in deps.keys())
    elif path.endswith("pyproject.toml") or path.endswith("requirements.txt"):
        for line in lines:
            cleaned = line.split("#", 1)[0].strip()
            cleaned = cleaned.strip(",").strip("'").strip('"')
            for separator in ("==", ">=", "<=", "~=", ">", "<", "="):
                if separator in cleaned:
                    cleaned = cleaned.split(separator, 1)[0].strip()
                    break
            if cleaned and cleaned.isascii():
                declared.add(cleaned)
    if not declared:
        return out
    for declared_name in declared:
        normalized_lookup = declared_name.lower()
        keys = candidate_to_keys.get(normalized_lookup) or candidate_to_keys.get(declared_name)
        if not keys:
            continue
        line_index = 1
        line_text = ""
        for index, line in enumerate(lines, start=1):
            if declared_name in line:
                line_index = index
                line_text = line
                break
        evidence = StaticReachabilityEvidence(
            kind="config_reference",
            file=path,
            line=line_index,
            symbol=declared_name,
            excerpt=(line_text or declared_name)[:500],
        )
        for key in keys:
            out.setdefault(key, []).append(evidence)
    return out


__all__ = [
    "DefaultReachabilityAnalyzer",
    "MAX_EVIDENCE_PER_FINDING",
    "ReachabilityAnalysisResult",
    "ReachabilityAnalyzer",
    "SourceFile",
    "finding_key",
]
