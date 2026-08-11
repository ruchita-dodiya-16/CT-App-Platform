"""
Internal Pydantic contracts for Project Analysis stage artifacts.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class SystemGraphEdge(BaseModel):
    from_node: str = Field(alias="from")
    to_node: str = Field(alias="to")
    edge_type: str
    confidence: float = 0.0
    evidence: List[str] = Field(default_factory=list)


class SystemGraphContract(BaseModel):
    project_id: int
    generated_at: str
    repos: List[Dict[str, Any]] = Field(default_factory=list)
    services: List[Dict[str, Any]] = Field(default_factory=list)
    edges: List[SystemGraphEdge] = Field(default_factory=list)
    external_dependencies: List[Dict[str, Any]] = Field(default_factory=list)
    datastores: List[Dict[str, Any]] = Field(default_factory=list)
    entrypoints: List[Dict[str, Any]] = Field(default_factory=list)
    runtime_influences: List[Dict[str, Any]] = Field(default_factory=list)


class ThreatFindingContract(BaseModel):
    title: str
    category: str
    severity_raw: str
    file_path: str
    line: int
    description: str
    exploit_scenario: str
    evidence: List[str] = Field(default_factory=list)
    recommendation: str
    owasp: Optional[str] = None
    cwe: Optional[str] = None
    confidence: Optional[float] = None


class SubAgentOutputContract(BaseModel):
    agent_name: str
    category: str
    run_id: str
    budget: Dict[str, Any] = Field(default_factory=dict)
    findings: List[ThreatFindingContract] = Field(default_factory=list)
    stats: Dict[str, Any] = Field(default_factory=dict)


class SupervisorAggregateContract(BaseModel):
    project_id: int
    sub_agent_runs: List[Dict[str, Any]] = Field(default_factory=list)
    aggregated_findings: List[Dict[str, Any]] = Field(default_factory=list)
    coverage_report: Dict[str, Any] = Field(default_factory=dict)
    dropped_duplicates: List[Dict[str, Any]] = Field(default_factory=list)
    caps_applied: List[Dict[str, Any]] = Field(default_factory=list)


class VerifiedFindingContract(BaseModel):
    title: str
    category: str
    severity_score: float
    severity_label: str
    verified_exploitability: bool
    file_path: str
    line: int
    owasp: Optional[str] = None
    cwe: Optional[str] = None
    confidence: float = 0.0


class VerifiedThreatModelContract(BaseModel):
    project_id: int
    verified_findings: List[VerifiedFindingContract] = Field(default_factory=list)
    risk_summary: Dict[str, Any] = Field(default_factory=dict)
    owasp_distribution: Dict[str, int] = Field(default_factory=dict)
    cwe_distribution: Dict[str, int] = Field(default_factory=dict)
    verification_notes: List[str] = Field(default_factory=list)


class ArchitectureContract(BaseModel):
    project_id: int
    diagram_nodes: List[Dict[str, Any]] = Field(default_factory=list)
    diagram_edges: List[Dict[str, Any]] = Field(default_factory=list)
    trust_boundaries: List[Dict[str, Any]] = Field(default_factory=list)
    data_flows: List[Dict[str, Any]] = Field(default_factory=list)
    assumptions: List[str] = Field(default_factory=list)
    open_questions: List[str] = Field(default_factory=list)
