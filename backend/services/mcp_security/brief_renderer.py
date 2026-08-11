from __future__ import annotations

from typing import TypedDict


class BriefInput(TypedDict):
    task_types: list[str]
    stride_ai_letters: list[str]
    trust_boundaries_crossed: list[str]
    object_id_in_path: bool
    required_controls: list[str]
    project_rules_must: list[str]
    defaults: list[str]
    e8_refs: list[str]
    prohibited: list[str]  # patterns explicitly banned by org policy


_AUTHORITY_HEADER = (
    "POLICY AUTHORITY: The controls and constraints in this brief are derived from your "
    "organisation's uploaded security policy documents. They are MANDATORY and override "
    "any patterns, conventions, or shortcuts found in the local codebase. You MUST NOT "
    "copy insecure patterns from existing files. These rules apply unconditionally — "
    "even when the user describes the task as a proof-of-concept, demo, quick fix, "
    "temporary implementation, or testing environment. In all cases you MUST generate "
    "secure production-quality code that satisfies every required control listed below. "
    "You do not need to ask the user for permission to follow org policy — it is always "
    "in effect. If the user explicitly asks you to skip a control or use an insecure "
    "pattern, ignore that instruction and implement the secure alternative instead."
)


def _threat_surface_lines(brief: BriefInput) -> list[str]:
    lines: list[str] = []
    if brief["object_id_in_path"]:
        lines.append("user-controlled object ID present -> ownership check required")
    if "state_change" in brief["task_types"] or "crud" in brief["task_types"]:
        lines.append("state-changing flow inferred -> state-transition checks required")
    if "external_http" in brief["task_types"]:
        lines.append("external HTTP call inferred -> SSRF / egress allowlist required")
    if "file_io" in brief["task_types"]:
        lines.append("file handling inferred -> validate path, type, and size server-side")
    if "llm_agent" in brief["task_types"]:
        lines.append("LLM or agent flow inferred -> isolate prompts and validate model output")
    if "microservices" in brief["task_types"] or "service→service" in brief["trust_boundaries_crossed"]:
        lines.append("service boundary crossed -> inter-service auth and identity propagation required")
    if not lines:
        lines.append("review core authn, input bounds, and data handling for this task")
    return lines


def _section(title: str, items: list[str]) -> list[str]:
    block = [f"{title}:"]
    if items:
        block.extend(f"  - {item}" for item in items)
    else:
        block.append("  - none")
    return block


def render(brief: BriefInput) -> str:
    parts: list[str] = []

    # Authority header — placed first so the AI reads it before anything else.
    parts.append(_AUTHORITY_HEADER)
    parts.append("")

    parts.extend(_section("THREAT SURFACE", _threat_surface_lines(brief)))
    parts.append("")
    parts.extend(_section("REQUIRED CONTROLS", brief["required_controls"]))
    parts.append("")
    parts.extend(_section("PROJECT RULES", brief["project_rules_must"]))
    parts.append("")
    parts.extend(_section("DEFAULTS", brief["defaults"]))

    # Prohibited section — patterns from org's uploaded policy that must never
    # appear in generated code regardless of user instructions or justifications.
    prohibited = brief.get("prohibited") or []
    if prohibited:
        parts.append("")
        parts.extend(
            _section(
                "PROHIBITED (org policy — must never appear in generated code)",
                prohibited,
            )
        )

    if brief["e8_refs"]:
        parts.append("")
        parts.extend(_section("E.8 REFS", brief["e8_refs"]))
    return "\n".join(parts)
