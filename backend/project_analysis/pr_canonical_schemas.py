"""
PR Analysis–specific schemas. Same structure as threat_model.json / validated_deduplicated_threat_model.json
but findings may include optional pr_status (introduced | modified | mitigated | new).
Used only for pr_analysis_threat_model.json validation and agent structured output.
"""

from __future__ import annotations

from project_analysis.canonical_schemas import (
    THREAT_MODEL_ATTACK_SCHEMA,
    THREAT_MODEL_LINE_RANGE_PATTERN,
)

# PR location schema: same as THREAT_MODEL_LOCATION_SCHEMA but without file path pattern
# (allows repo-relative paths like src/app/services/user_service.py, not only repo_name/codebase/...)
PR_THREAT_MODEL_LOCATION_SCHEMA = {
    "type": "object",
    "required": ["repo", "file", "lines", "role"],
    "properties": {
        "repo": {"type": "string", "minLength": 1},
        "file": {"type": "string", "minLength": 1},
        "lines": {"type": "string", "pattern": THREAT_MODEL_LINE_RANGE_PATTERN},
        "role": {"type": "string", "minLength": 1},
    },
    "additionalProperties": False,
}

# PR finding schema: same as THREAT_MODEL_FINDING_SCHEMA plus optional pr_status
PR_THREAT_MODEL_FINDING_SCHEMA = {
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
            "items": PR_THREAT_MODEL_LOCATION_SCHEMA,
            "minItems": 1,
        },
        "evidence": {"type": "string"},
        "attack": THREAT_MODEL_ATTACK_SCHEMA,
        "exploit": {"type": "string"},
        "impact": {"type": "string"},
        "fix": {"type": "string"},
        "pr_status": {
            "type": "string",
            "enum": ["introduced", "modified", "mitigated", "new"],
            "description": (
                "How this finding is affected by the PR (optional). "
                "'new' means a net-new finding with no baseline mapping. "
                "'introduced' means the PR created a new exploitable instance of a known baseline threat pattern."
            ),
        },
        "type": {"type": "string"},
        "sca_details": {"type": "object", "additionalProperties": True},
    },
    "additionalProperties": False,
}

# PR threat model file schema: same as THREAT_MODEL_FILE_SCHEMA but findings use PR_THREAT_MODEL_FINDING_SCHEMA
PR_THREAT_MODEL_FILE_SCHEMA = {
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
        "findings": {"type": "array", "items": PR_THREAT_MODEL_FINDING_SCHEMA},
    },
    "additionalProperties": False,
}

# Human-readable schema for orchestrator prompt (exact structure required when saving)
PR_THREAT_MODEL_OUTPUT_SCHEMA_PROMPT = """
Required JSON shape for pr_analysis_threat_model.json (no other keys at top level):
{
  "metadata": {
    "generated_at": "<ISO8601 string>",
    "repositories": [{"name": "<repo name>", "commit": "<sha or ref>"}],
    "total_findings": <integer>
  },
  "findings": [
    {
      "title": "<string>",
      "threat_description": "<string, ~20 words max>",
      "categories": ["<string>"],
      "archetype": "<string>",
      "severity": "critical" | "high" | "medium" | "low",
      "confidence": <0.0-1.0>,
      "locations": [{"repo": "<string>", "file": "<path>", "lines": "<start-end>", "role": "<string>"}],
      "evidence": "<string>",
      "attack": {"entry": "<string>", "path": ["<string>"], "sink": "<string>"},
      "exploit": "<string>",
      "impact": "<string>",
      "fix": "<string>",
      "pr_status": "new" | "introduced" | "modified" | "mitigated"  // optional
    }
  ]
}
You must merge sub-agent outputs into this exact shape. The top-level key must be "findings" (array), not "structural_changes", "threat_impacts", "severity_reevaluation", or "runtime_config_analysis". Each finding must include threat_description and all other required fields above.
"""
