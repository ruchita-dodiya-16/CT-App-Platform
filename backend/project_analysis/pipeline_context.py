"""
Typed PipelineContext passed between pipeline stage nodes.

Replaces disk re-reading between stages. Each stage function populates its
own field in the context and passes it to the next stage. Stages still write
artifacts to disk (preserving existing downstream consumers) but also update
this in-memory object.

Design constraints:
  - Pure dataclass, no methods other than trivial helpers.
  - One field per stage; only that stage may mutate its own field.
  - Stages write to disk AND populate context in-memory.
  - ``degraded_stages`` accumulates names of stages that hit quality-gate failures.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RuntimeSummary:
    """Stage 1 output: runtime configuration overview."""

    locations: list[str] = field(default_factory=list)
    """Config file paths discovered (repo-relative for VFS, absolute for cloned)."""

    summary_text: str = ""
    """Free-text summary of runtime config for downstream stage prompts."""

    raw_response: str = ""
    """Full agent response text from the runtime-configuration stage."""


@dataclass
class ArchitectureSkeleton:
    """Stage 2 output: architecture diagram and module list."""

    mermaid: str = ""
    """Mermaid diagram content."""

    node_count: int = 0
    """Number of nodes in the architecture diagram (used for quality gates)."""

    edge_count: int = 0
    """Number of edges in the architecture diagram."""

    raw_response: str = ""
    """Full agent response text from the architecture stage."""


@dataclass
class ThreatModel:
    """Stage 3 output: aggregated threat findings from all sub-agents."""

    findings: list[dict[str, Any]] = field(default_factory=list)
    """List of finding dicts from threat sub-agents."""

    sub_agent_results: dict[str, str] = field(default_factory=dict)
    """Raw text output from each sub-agent, keyed by agent name."""

    raw_response: str = ""
    """Full agent response text from the threat_modeler stage."""


@dataclass
class ValidatedThreatModel:
    """Stage 4 output: verified and deduplicated threat findings."""

    findings: list[dict[str, Any]] = field(default_factory=list)
    """Verified, deduplicated findings from the verification stage."""

    raw_response: str = ""
    """Full agent response text from the verification stage."""


@dataclass
class ManifestData:
    """Pre-built codebase manifest from manifest_builder."""

    data: dict[str, Any] = field(default_factory=dict)
    """Raw manifest dict (same shape as build_manifest() return value)."""

    prompt_text: str = ""
    """Rendered manifest text for embedding in stage prompts."""

    total_files: int = 0
    """Total file count across all repos."""

    vfs_mode: bool = False
    """True when the manifest was built via VFS (zero-clone mode)."""


@dataclass
class PipelineContext:
    """Typed context passed between project-analysis pipeline stage nodes.

    Every stage function receives this context and may populate its designated
    field. Stages must not read or write fields owned by other stages.

    Stage ownership:
      - Stage 1 (runtime_config): populates ``runtime_summary``
      - Stage 2 (architecture):   populates ``architecture``
      - Stage 3 (threat_modeler): populates ``threat_findings``
      - Stage 4 (verification):   populates ``validated_findings``

    ``degraded_stages`` is written by any stage that hits a quality-gate failure.
    """

    scope: Any  # AnalysisScope — typed but kept as Any to avoid circular import
    """Project/org identity."""

    correlation_id: str = ""
    """Celery task ID / trace correlation ID; propagated to all sub-agents."""

    manifest: ManifestData = field(default_factory=ManifestData)
    """Pre-built codebase manifest populated before Stage 3."""

    runtime_summary: RuntimeSummary | None = None
    """Populated by Stage 1 (runtime-configuration)."""

    architecture: ArchitectureSkeleton | None = None
    """Populated by Stage 2 (architecture)."""

    threat_findings: ThreatModel | None = None
    """Populated by Stage 3 (threat_modeler)."""

    validated_findings: ValidatedThreatModel | None = None
    """Populated by Stage 4 (verification-engine)."""

    degraded_stages: list[str] = field(default_factory=list)
    """Stages that completed with quality-gate warnings; set degraded=True in API."""

    metadata: dict[str, Any] = field(default_factory=dict)
    """Arbitrary metadata attached by stages for downstream use."""

    def mark_degraded(self, stage_name: str) -> None:
        """Record that stage_name hit a quality-gate failure."""
        if stage_name not in self.degraded_stages:
            self.degraded_stages.append(stage_name)

    @property
    def is_degraded(self) -> bool:
        """True if any stage hit a quality-gate failure."""
        return bool(self.degraded_stages)
