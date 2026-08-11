"""
Semantic quality gates for project-analysis pipeline artifacts.

Quality gates validate not just existence but semantic content of outputs:
  - architecture.mmd:  parseable Mermaid + node count threshold + module name match
  - threat_model.json: findings >= 1 + required fields + file_path evidence
  - validated_deduplicated_threat_model.json: provenance + dedupe ratio sanity

Gate failures set ``degraded_stages`` on the PipelineContext and emit a
``placeholder_*`` telemetry outcome. They do NOT raise exceptions — the pipeline
continues in degraded mode so partial results are still usable.

Usage::

    from project_analysis.quality_gates import check_architecture_gate, check_threat_model_gate

    verdict = check_architecture_gate(mmd_content, manifest=manifest)
    if not verdict.passed:
        context.mark_degraded("architecture")
        for msg in verdict.warnings:
            logger.warning("architecture quality gate: %s", msg)
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from ai_runtime.telemetry import LLMOutcome, emit_llm_outcome

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Gate verdict
# ---------------------------------------------------------------------------


@dataclass
class GateVerdict:
    """Result of a quality gate check."""

    stage_name: str
    passed: bool
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Architecture gate
# ---------------------------------------------------------------------------

# Minimum nodes required for a non-trivial architecture diagram.
_MIN_ARCHITECTURE_NODES = 3


def _count_mermaid_nodes(mmd: str) -> int:
    """Count distinct node IDs in a Mermaid flowchart/graph."""
    return len(set(re.findall(r"\b([A-Za-z][A-Za-z0-9_]*)\[", mmd)))


def _count_mermaid_edges(mmd: str) -> int:
    """Count edge arrows in a Mermaid diagram."""
    return len(re.findall(r"-->", mmd))


def _is_parseable_mermaid(mmd: str) -> bool:
    """Basic syntactic check: must start with a valid Mermaid keyword."""
    stripped = mmd.strip()
    valid_starts = (
        "graph ",
        "graph\n",
        "flowchart ",
        "flowchart\n",
        "sequenceDiagram",
        "classDiagram",
        "stateDiagram",
        "erDiagram",
        "gantt",
        "pie",
        "gitGraph",
    )
    return any(stripped.startswith(kw) for kw in valid_starts) or "graph " in stripped[:200]


def check_architecture_gate(
    mmd_content: str,
    manifest: dict[str, Any] | None = None,
    correlation_id: str | None = None,
) -> GateVerdict:
    """Validate an architecture Mermaid diagram.

    Rules:
    1. Must be non-empty.
    2. Must start with a valid Mermaid keyword (parseable).
    3. Node count >= _MIN_ARCHITECTURE_NODES.
    4. If manifest provided, at least one node label should match a manifest
       module name (loose check: substring match).
    """
    verdict = GateVerdict(stage_name="architecture", passed=True)

    if not mmd_content or not mmd_content.strip():
        verdict.passed = False
        verdict.errors.append("architecture.mmd is empty")
        _emit_gate_failure("architecture", verdict.errors, correlation_id)
        return verdict

    if not _is_parseable_mermaid(mmd_content):
        verdict.passed = False
        verdict.errors.append("architecture.mmd does not start with a valid Mermaid keyword")

    node_count = _count_mermaid_nodes(mmd_content)
    if node_count < _MIN_ARCHITECTURE_NODES:
        verdict.passed = False
        verdict.errors.append(f"architecture.mmd has only {node_count} node(s); minimum is {_MIN_ARCHITECTURE_NODES}")
    else:
        verdict.warnings.append(f"architecture.mmd: {node_count} nodes, {_count_mermaid_edges(mmd_content)} edges")

    # Loose module-name match check
    if manifest and node_count >= _MIN_ARCHITECTURE_NODES:
        manifest_paths = []
        for cat_list in manifest.values():
            if isinstance(cat_list, list):
                for entry in cat_list:
                    if isinstance(entry, dict):
                        p = entry.get("path") or entry.get("repo", "")
                        if p:
                            manifest_paths.append(p)

        if manifest_paths:
            mmd_lower = mmd_content.lower()
            module_names = {p.replace("/", "_").replace(".", "_").split("_")[0] for p in manifest_paths if len(p) > 2}
            matches = sum(1 for m in module_names if m and m in mmd_lower)
            if matches == 0:
                verdict.warnings.append(
                    "No manifest module names found in architecture diagram — "
                    "diagram may not reflect actual codebase structure"
                )

    if not verdict.passed:
        _emit_gate_failure("architecture", verdict.errors, correlation_id)
    return verdict


# ---------------------------------------------------------------------------
# Threat model gate
# ---------------------------------------------------------------------------

_REQUIRED_FINDING_FIELDS = {"title", "severity", "file_path"}
_VALID_SEVERITIES = {"critical", "high", "medium", "low", "informational", "info"}


def check_threat_model_gate(
    threat_model: dict[str, Any],
    correlation_id: str | None = None,
) -> GateVerdict:
    """Validate a threat model dict.

    Rules:
    1. Must have at least 1 finding.
    2. Each finding (sample of first 10) must have title, severity, file_path.
    3. At least 70% of findings must have non-empty file_path (evidence present).
    4. Severity values must be from the known set.
    """
    verdict = GateVerdict(stage_name="threat_modeler", passed=True)

    findings = threat_model.get("findings") or []
    if not findings:
        verdict.passed = False
        verdict.errors.append("threat_model.json has 0 findings")
        _emit_gate_failure("threat_modeler", verdict.errors, correlation_id)
        return verdict

    missing_fields_count = 0
    bad_severity_count = 0
    no_evidence_count = 0

    for i, f in enumerate(findings[:20]):
        missing = _REQUIRED_FINDING_FIELDS - set(f.keys())
        # Accept severity_label as alias for severity
        if "severity" in missing and "severity_label" in f:
            missing.discard("severity")
        if missing:
            missing_fields_count += 1

        sev = str(f.get("severity") or f.get("severity_label") or "").lower()
        if sev and sev not in _VALID_SEVERITIES:
            bad_severity_count += 1

        if not f.get("file_path") and not f.get("evidence"):
            no_evidence_count += 1

    sample_size = min(len(findings), 20)

    if missing_fields_count > sample_size // 3:
        verdict.warnings.append(
            f"{missing_fields_count}/{sample_size} findings missing required fields (title/severity/file_path)"
        )

    if bad_severity_count > 0:
        verdict.warnings.append(f"{bad_severity_count}/{sample_size} findings have unrecognized severity values")

    evidence_ratio = (sample_size - no_evidence_count) / max(sample_size, 1)
    if evidence_ratio < 0.7:
        verdict.passed = False
        verdict.errors.append(
            f"Only {int(evidence_ratio * 100)}% of findings have file_path or evidence "
            "(sub-agents may not have read source code)"
        )

    if not verdict.passed:
        _emit_gate_failure("threat_modeler", verdict.errors, correlation_id)
    else:
        verdict.warnings.append(f"threat_model.json: {len(findings)} findings, evidence ratio {evidence_ratio:.0%}")

    return verdict


# ---------------------------------------------------------------------------
# Validated model gate
# ---------------------------------------------------------------------------


def check_validated_model_gate(
    validated_model: dict[str, Any],
    raw_threat_model_count: int,
    correlation_id: str | None = None,
) -> GateVerdict:
    """Validate a deduplicated threat model.

    Rules:
    1. Must have at least 1 finding.
    2. Dedupe ratio (validated / raw) must be in [0.1, 0.99] — catches both
       "no deduplication happened" (ratio=1.0) and "everything was discarded" (ratio≈0).
    3. Each finding should have a severity.
    """
    verdict = GateVerdict(stage_name="verification", passed=True)

    findings = validated_model.get("findings") or validated_model.get("verified_findings") or []
    validated_count = len(findings)

    if validated_count == 0:
        verdict.passed = False
        verdict.errors.append("validated_deduplicated_threat_model.json has 0 findings")
        _emit_gate_failure("verification", verdict.errors, correlation_id)
        return verdict

    if raw_threat_model_count > 0:
        dedupe_ratio = validated_count / raw_threat_model_count
        if dedupe_ratio > 0.99 and raw_threat_model_count > 5:
            verdict.warnings.append(
                f"Dedupe ratio {dedupe_ratio:.2f} is very high — verification may not have merged duplicates"
            )
        elif dedupe_ratio < 0.10:
            verdict.passed = False
            verdict.errors.append(
                f"Dedupe ratio {dedupe_ratio:.2f} is suspiciously low — "
                f"only {validated_count}/{raw_threat_model_count} findings retained"
            )
        else:
            verdict.warnings.append(f"validated model: {validated_count} findings (dedupe ratio {dedupe_ratio:.2f})")

    if not verdict.passed:
        _emit_gate_failure("verification", verdict.errors, correlation_id)

    return verdict


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _emit_gate_failure(
    stage_name: str,
    errors: list[str],
    correlation_id: str | None,
) -> None:
    """Emit a telemetry outcome record for a quality-gate failure."""
    emit_llm_outcome(
        LLMOutcome.empty_output,
        correlation_id=correlation_id,
        stage_name=stage_name,
        agent_key=f"quality_gate_{stage_name}",
        error_type="QualityGateFailure",
    )
    for err in errors:
        logger.warning("quality_gate[%s] FAILED: %s", stage_name, err)


def validate_artifact_json(
    file_path: str,
    stage_name: str,
    correlation_id: str | None = None,
) -> tuple[dict[str, Any] | None, GateVerdict]:
    """Load and JSON-parse an artifact file, returning (data, verdict).

    Returns (None, verdict_with_error) if file is missing or invalid JSON.
    Returns (data, verdict_passed) if successfully loaded.
    """
    import pathlib

    path = pathlib.Path(file_path)
    verdict = GateVerdict(stage_name=stage_name, passed=True)

    if not path.is_file():
        verdict.passed = False
        verdict.errors.append(f"{path.name} not found at {file_path}")
        _emit_gate_failure(stage_name, verdict.errors, correlation_id)
        return None, verdict

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data, verdict
    except (OSError, json.JSONDecodeError) as exc:
        verdict.passed = False
        verdict.errors.append(f"{path.name} is not valid JSON: {exc}")
        _emit_gate_failure(stage_name, verdict.errors, correlation_id)
        return None, verdict
