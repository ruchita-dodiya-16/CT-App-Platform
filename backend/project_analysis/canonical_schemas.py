"""
Single source of truth for Project Analysis artifact schemas.

Use this module for:
- JSON Schema validation (same dicts used by schema_validator)
- Prompt and agent instruction text (human-readable schema descriptions)

All prompts and validation must reference these definitions so the pipeline
stays consistent and scalable.
"""

from __future__ import annotations

from project_analysis.constants import FILE_PATH_INSTRUCTION, LOCATION_LINES_INSTRUCTION

# Schema version tags (used in artifacts and prompts)
SCHEMA_VERSION_SYSTEM_GRAPH = "structural_graph.v1"
SCHEMA_VERSION_ARCHITECTURE = "architecture.v1"
SCHEMA_VERSION_SUPERVISOR_AGGREGATE = "supervisor_aggregate.v1"
SCHEMA_VERSION_VERIFIED_THREAT_MODEL = "verified_threat_model.v1"
SCHEMA_VERSION_THREAT_CANDIDATE = "threat_candidate.v1"
SCHEMA_VERSION_THREAT_MODEL_FILE = "threat_model_file.v1"

# -----------------------------------------------------------------------------
# JSON Schemas (for validation)
# -----------------------------------------------------------------------------

SYSTEM_GRAPH_SCHEMA = {
    "type": "object",
    "required": [
        "project_id",
        "generated_at",
        "repos",
        "services",
        "edges",
        "external_dependencies",
        "datastores",
        "entrypoints",
        "runtime_influences",
    ],
    "properties": {
        "project_id": {"type": "integer"},
        "generated_at": {"type": "string"},
        "schema_version": {"type": "string"},
        "repos": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["repo_id", "full_name", "path"],
                "properties": {
                    "repo_id": {"type": "integer"},
                    "full_name": {"type": "string"},
                    "path": {"type": "string"},
                    "provider": {"type": "string"},
                    "branch": {"type": "string"},
                },
                "additionalProperties": True,
            },
        },
        "services": {"type": "array", "items": {"type": "object"}},
        "edges": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["from", "to", "edge_type", "confidence", "evidence"],
                "properties": {
                    "from": {"type": "string"},
                    "to": {"type": "string"},
                    "edge_type": {"type": "string"},
                    "confidence": {"type": "number"},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                },
                "additionalProperties": True,
            },
        },
        "external_dependencies": {"type": "array", "items": {"type": "object"}},
        "datastores": {"type": "array", "items": {"type": "object"}},
        "entrypoints": {"type": "array", "items": {"type": "object"}},
        "runtime_influences": {"type": "array", "items": {"type": "object"}},
    },
    "additionalProperties": True,
}

ARCHITECTURE_SCHEMA = {
    "type": "object",
    "required": [
        "project_id",
        "diagram_nodes",
        "diagram_edges",
        "trust_boundaries",
        "data_flows",
        "assumptions",
        "open_questions",
    ],
    "properties": {
        "project_id": {"type": "integer"},
        "schema_version": {"type": "string"},
        "diagram_nodes": {"type": "array", "items": {"type": "object"}},
        "diagram_edges": {"type": "array", "items": {"type": "object"}},
        "trust_boundaries": {"type": "array", "items": {"type": "object"}},
        "data_flows": {"type": "array", "items": {"type": "object"}},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
    },
    "additionalProperties": True,
}

SUPERVISOR_AGGREGATE_SCHEMA = {
    "type": "object",
    "required": [
        "project_id",
        "sub_agent_runs",
        "aggregated_findings",
        "coverage_report",
        "dropped_duplicates",
        "caps_applied",
    ],
    "properties": {
        "project_id": {"type": "integer"},
        "schema_version": {"type": "string"},
        "sub_agent_runs": {"type": "array", "items": {"type": "object"}},
        "aggregated_findings": {
            "oneOf": [
                {"type": "array", "items": {"type": "object"}},
                {"type": "number"},
                {"type": "integer"},
            ]
        },
        "coverage_report": {"type": "object"},
        "dropped_duplicates": {"type": "array", "items": {"type": "object"}},
        "caps_applied": {
            "oneOf": [
                {"type": "array", "items": {"type": "object"}},
                {"type": "object"},
            ]
        },
    },
    "additionalProperties": True,
}

VERIFIED_THREAT_MODEL_SCHEMA = {
    "type": "object",
    "required": [
        "project_id",
        "verified_findings",
        "risk_summary",
        "owasp_distribution",
        "cwe_distribution",
        "verification_notes",
    ],
    "properties": {
        "project_id": {"type": "integer"},
        "schema_version": {"type": "string"},
        "risk_summary": {"type": "object"},
        "owasp_distribution": {"type": "object"},
        "cwe_distribution": {"type": "object"},
        "verification_notes": {"type": "array", "items": {"type": "string"}},
        "verified_findings": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "title",
                    "category",
                    "severity_score",
                    "severity_label",
                    "verified_exploitability",
                    "file_path",
                    "line",
                    "owasp",
                    "cwe",
                    "confidence",
                ],
                "properties": {
                    "title": {"type": "string"},
                    "category": {"type": "string"},
                    "severity_score": {"type": "number"},
                    "severity_label": {"type": "string"},
                    "verified_exploitability": {
                        "oneOf": [
                            {"type": "boolean"},
                            {"type": "string"},
                            {"type": "object"},
                        ]
                    },
                    "file_path": {"type": "string"},
                    "line": {"type": "integer"},
                    "owasp": {
                        "oneOf": [
                            {"type": "string"},
                            {"type": "null"},
                            {"type": "array", "items": {"type": "string"}},
                        ]
                    },
                    "cwe": {
                        "oneOf": [
                            {"type": "string"},
                            {"type": "null"},
                            {"type": "array", "items": {"type": "string"}},
                        ]
                    },
                    "confidence": {"type": "number"},
                },
                "additionalProperties": True,
            },
        },
    },
    "additionalProperties": True,
}

SUB_AGENT_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["agent_name", "category", "run_id", "budget", "findings", "stats"],
    "properties": {
        "agent_name": {"type": "string"},
        "category": {"type": "string"},
        "run_id": {"type": "string"},
        "budget": {"type": "object"},
        "stats": {"type": "object"},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "title",
                    "category",
                    "severity_raw",
                    "file_path",
                    "line",
                    "description",
                    "exploit_scenario",
                    "evidence",
                    "recommendation",
                ],
                "properties": {
                    "title": {"type": "string"},
                    "category": {"type": "string"},
                    "severity_raw": {"type": "string"},
                    "file_path": {"type": "string"},
                    "line": {"type": "integer"},
                    "description": {"type": "string"},
                    "exploit_scenario": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                    "recommendation": {"type": "string"},
                    "owasp": {
                        "oneOf": [
                            {"type": "string"},
                            {"type": "null"},
                            {"type": "array", "items": {"type": "string"}},
                        ]
                    },
                    "cwe": {
                        "oneOf": [
                            {"type": "string"},
                            {"type": "null"},
                            {"type": "array", "items": {"type": "string"}},
                        ]
                    },
                    "confidence": {"type": ["number", "null"]},
                },
                "additionalProperties": True,
            },
        },
    },
    "additionalProperties": True,
}

# Minimal top-level schema for Claude Agent SDK structured output (output_format).
# Only enforces the five required keys; we validate contents with SCHEMA_REGISTRY afterward.
FINAL_REPORT_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "system_graph",
        "architecture",
        "supervisor_aggregate",
        "verified_threat_model",
        "deterministic_findings",
    ],
    "properties": {
        "system_graph": {"type": "object"},
        "architecture": {"type": "object"},
        "supervisor_aggregate": {"type": "object"},
        "verified_threat_model": {"type": "object"},
        "deterministic_findings": {"type": "object"},
    },
    "additionalProperties": True,
}

# Exact structured output schema for meta-orchestrator.
# Agent returns only this shape; all other artifacts are saved as the 3 analysis files.
# Frontend displays architecture_mermaid and validated_deduplicated_threat_model.findings.

# Threat model file format (threat_model.json and validated_deduplicated_threat_model.json).
# Both files must use this exact schema.
THREAT_MODEL_METADATA_SCHEMA = {
    "generated_at": "ISO timestamp",
    "repositories": [{"name": "string", "commit": "string"}],
    "total_findings": "integer",
}
THREAT_MODEL_FILE_PATH_PATTERN = r"^[^/\\\\]+/codebase(?:/.*)?$"
THREAT_MODEL_LINE_RANGE_PATTERN = r"^\d+-\d+$"

THREAT_MODEL_LOCATION_SCHEMA = {
    "type": "object",
    "required": ["repo", "file", "lines", "role"],
    "properties": {
        "repo": {"type": "string", "minLength": 1},
        "file": {"type": "string", "pattern": THREAT_MODEL_FILE_PATH_PATTERN},
        "lines": {"type": "string", "pattern": THREAT_MODEL_LINE_RANGE_PATTERN},
        "role": {"type": "string", "minLength": 1},
    },
    "additionalProperties": False,
}

THREAT_MODEL_ATTACK_SCHEMA = {
    "type": "object",
    "required": ["entry", "path", "sink"],
    "properties": {
        "entry": {"type": "string"},
        "path": {"type": "array", "items": {"type": "string"}},
        "sink": {"type": "string"},
    },
    "additionalProperties": False,
}

THREAT_MODEL_FINDING_SCHEMA = {
    "type": "object",
    "required": [
        "title",
        "threat_description",
        "categories",
        "archetype",
        "severity",
        "confidence",
        "locations",
        "evidence",
        "attack",
        "exploit",
        "impact",
        "fix",
    ],
    "properties": {
        "title": {"type": "string", "minLength": 1},
        "threat_description": {"type": "string", "minLength": 1},
        "categories": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "archetype": {"type": "string", "minLength": 1},
        "severity": {"type": "string", "enum": ["critical", "high", "medium", "low"]},
        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "locations": {
            "type": "array",
            "items": THREAT_MODEL_LOCATION_SCHEMA,
            "minItems": 1,
        },
        "evidence": {"type": "string"},
        "attack": THREAT_MODEL_ATTACK_SCHEMA,
        "exploit": {"type": "string"},
        "impact": {"type": "string"},
        "fix": {"type": "string"},
        "type": {"type": "string"},
        "sca_details": {"type": "object", "additionalProperties": True},
    },
    "additionalProperties": False,
}

THREAT_MODEL_FILE_SCHEMA = {
    "type": "object",
    "required": ["metadata", "findings"],
    "properties": {
        "metadata": {
            "type": "object",
            "required": ["generated_at", "repositories", "total_findings"],
            "properties": {
                "generated_at": {"type": "string"},
                "repositories": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["name", "commit"],
                        "properties": {
                            "name": {"type": "string", "minLength": 1},
                            "commit": {"type": "string"},
                        },
                        "additionalProperties": False,
                    },
                },
                "total_findings": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        },
        "findings": {"type": "array", "items": THREAT_MODEL_FINDING_SCHEMA},
    },
    "additionalProperties": False,
}

THREAT_MODEL_FINDING_SCHEMA_PROMPT = (
    "Threat model file schema: { metadata: { generated_at, repositories[{name, commit}], total_findings }, findings: [...] }. "
    "Each finding has title, threat_description (~20 words max), categories[], archetype "
    "(untrusted_input_to_sink|authorization_invariant_violation|integrity_boundary_cross|runtime_exposure_mismatch|"
    "state_machine_violation|dangerous_capability_reachable), severity (critical|high|medium|low), confidence (0-1), "
    "locations[{ repo, file, lines, role }], evidence, attack{ entry, path[], sink }, exploit, impact, fix. "
    "Use start-end in locations[].lines (string 'start-end' or object { start, end }); keep locations[].role to 5 words or fewer; keep threat_description to about 20 words or fewer. "
    + LOCATION_LINES_INSTRUCTION
    + " "
    + FILE_PATH_INSTRUCTION
)

# Exact Mermaid format description for architecture_mermaid string.
ARCHITECTURE_MERMAID_DESCRIPTION = (
    "Full Mermaid diagram content. First line must be exactly 'flowchart TD'. "
    "Subgraph titles in double quotes. Node IDs: [A-Za-z][A-Za-z0-9_]*. "
    "Node labels and edge labels in double quotes. No nested subgraphs, no chained arrows. "
    "The results page may parse the diagram for nodes/edges; keep syntax to flowchart TD, subgraph/end, node definitions, and edges (--> or ---) so parsing does not fail. "
    "Must pass validate_mermaid_diagram before returning."
)

META_ORCHESTRATOR_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["architecture_mermaid", "validated_deduplicated_threat_model"],
    "properties": {
        "architecture_mermaid": {
            "type": "string",
            "description": ARCHITECTURE_MERMAID_DESCRIPTION,
        },
        "validated_deduplicated_threat_model": {
            **THREAT_MODEL_FILE_SCHEMA,
            "description": "Final verified, de-duplicated threat model from Verification Engine and displayed in frontend.",
        },
    },
    "additionalProperties": False,
}

SCHEMA_REGISTRY = {
    "system_graph": SYSTEM_GRAPH_SCHEMA,
    "sub_agent_output": SUB_AGENT_OUTPUT_SCHEMA,
    "supervisor_aggregate": SUPERVISOR_AGGREGATE_SCHEMA,
    "verified_threat_model": VERIFIED_THREAT_MODEL_SCHEMA,
    "architecture": ARCHITECTURE_SCHEMA,
    "threat_model_file": THREAT_MODEL_FILE_SCHEMA,
}

# -----------------------------------------------------------------------------
# Human-readable schema text for prompts and agent instructions
# -----------------------------------------------------------------------------

SYSTEM_GRAPH_SCHEMA_PROMPT = f"""
schema_version: "{SCHEMA_VERSION_SYSTEM_GRAPH}"

Required top-level: schema_version, project_id (integer), generated_at (ISO 8601 UTC string), repos, services, edges, external_dependencies, datastores, entrypoints, runtime_influences.

- repos: array of {{ repo_id (int), full_name (string), path (string); optional: provider, branch }}.
- services: array of service descriptors (object per service).
- edges: array of {{ "from" (string), "to" (string), edge_type (string), confidence (number 0-1), evidence (array of strings) }}. Use "from" and "to" as literal keys for source and target node identifiers.
- external_dependencies, datastores, entrypoints, runtime_influences: arrays of objects.

Ordering: sort edges by (from, to, edge_type); sort repos by repo_id.
"""

ARCHITECTURE_SCHEMA_PROMPT = f"""
schema_version: "{SCHEMA_VERSION_ARCHITECTURE}"

Required top-level: schema_version, project_id, diagram_nodes, diagram_edges, trust_boundaries, data_flows, assumptions (array of strings), open_questions (array of strings).

- diagram_nodes: array of {{ id, type, label?, repo_id?, path? }}.
- diagram_edges: array of {{ from_id, to_id, edge_type?, evidence? }}.
- trust_boundaries: array of {{ id, name, type, members (node ids), evidence? }}.
- data_flows: array of {{ from_id, to_id, data_type?, path_evidence? }}.

Ordering: sort diagram_nodes by id; sort diagram_edges by (from_id, to_id).
"""

SUPERVISOR_AGGREGATE_SCHEMA_PROMPT = f"""
schema_version: "{SCHEMA_VERSION_SUPERVISOR_AGGREGATE}"

Required: project_id, sub_agent_runs, aggregated_findings, coverage_report, dropped_duplicates, caps_applied.
Ordering: aggregated_findings sorted by severity (desc), category, file_path, line.
"""

VERIFIED_THREAT_MODEL_SCHEMA_PROMPT = f"""
schema_version: "{SCHEMA_VERSION_VERIFIED_THREAT_MODEL}"

Required: project_id, verified_findings, risk_summary, owasp_distribution, cwe_distribution, verification_notes (array of strings).
Per finding: title, category, severity_score (number), severity_label (string), verified_exploitability (boolean), file_path, line, owasp (string|null), cwe (string|null), confidence (number).
Ordering: verified_findings sorted by (-severity_score, category, file_path, line).
"""

# Combined final report structure (for meta-orchestrator and build_starting_prompt)
FINAL_REPORT_STRUCTURE_PROMPT = f"""
Final combined report must be a single JSON object with these top-level keys (all required for extraction):
- system_graph: {SCHEMA_VERSION_SYSTEM_GRAPH} (repos, services, edges with "from"/"to"/edge_type/confidence/evidence, external_dependencies, datastores, entrypoints, runtime_influences).
- architecture: {SCHEMA_VERSION_ARCHITECTURE} (diagram_nodes, diagram_edges, trust_boundaries, data_flows, assumptions, open_questions).
- supervisor_aggregate: {SCHEMA_VERSION_SUPERVISOR_AGGREGATE} (sub_agent_runs, aggregated_findings, coverage_report, dropped_duplicates, caps_applied).
- verified_threat_model: {SCHEMA_VERSION_VERIFIED_THREAT_MODEL} (verified_findings, risk_summary, owasp_distribution, cwe_distribution, verification_notes).
- deterministic_findings: {{ findings (array), dropped (array), count (int), semantic_threshold (number) }}.

Every artifact must include schema_version. Edges in system_graph must use "from" and "to" (literal keys), not from_service/to_service.
"""
