"""Tier 3 developer-assist: structured prompt for minimal manual / AI-assisted fixes.

Every Tier-3 prompt includes an MCP instruction so that IDE agents (Cursor,
Claude Code, etc.) can use MCP to inspect full repository context and trace
the vulnerable source-to-sink path before proposing a fix.

The prompt also includes:
- Why AutoFix could not automatically patch this finding.
- Recommended manual steps specific to the vulnerability type.
- Security reasoning from the simulation agent when available.
- A ready-to-paste Cursor/IDE prompt constrained to "fix only this finding".
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def build_developer_prompt(
    finding: dict[str, Any],
    source_file: Path | None,
    original_code: str | None,
    exploit_context: dict[str, Any] | None,
    fix_intent: dict[str, Any] | None,
    *,
    reason: str,
    autofix_stop_reason: str = "",
    fix_recommendations: list[str] | None = None,
    security_reasoning: str = "",
    simulation_risks: list[str] | None = None,
    constraints: tuple[str, ...] = (
        "Produce a minimal unified diff only (no prose outside the diff unless asked).",
        "Preserve existing behavior outside the vulnerability.",
        "Do not weaken authentication or introduce insecure fallbacks.",
    ),
) -> str:
    """Rich Tier-3 prompt for IDE / copilot.

    Parameters
    ----------
    finding, source_file, original_code, exploit_context, fix_intent:
        Standard finding + source context.
    reason:
        Short label describing why AutoFix stopped (e.g. strategy name,
        "ai_assisted_unknown", "no_pattern_match").
    autofix_stop_reason:
        Human-readable explanation of why AutoFix could not auto-patch.
        Defaults to a generic message derived from ``reason``.
    fix_recommendations:
        Ordered list of manual fix steps specific to the vulnerability type.
    security_reasoning:
        Security reasoning text from the simulation agent (when available).
    simulation_risks:
        Risk items from the simulation verdict (when available).
    constraints:
        Override for the "Instructions" bullet list.
    """
    title = str(finding.get("title") or "Security finding")
    threat = str(finding.get("threat_description") or "")
    sev = str(finding.get("severity") or "")
    evidence = str(finding.get("evidence") or "")
    fix_hint = str(finding.get("fix") or "")
    exploit = str(finding.get("exploit") or "")
    finding_id = str(finding.get("id") or finding.get("finding_id") or "")
    archetype = str(finding.get("archetype") or finding.get("type") or "")

    snippet = ""
    if original_code and fix_intent:
        loc = fix_intent.get("location") or {}
        try:
            start = max(1, int(loc.get("start_line", 1)))
            end = max(start, int(loc.get("end_line", start)))
            all_lines = original_code.splitlines()
            ctx_start = max(0, start - 4)
            ctx_end = min(len(all_lines), end + 4)
            slice_lines = all_lines[ctx_start:ctx_end]
            snippet = "\n".join(f"{ctx_start + i + 1:4} | {ln}" for i, ln in enumerate(slice_lines))
        except (TypeError, ValueError):
            snippet = original_code[:4000]
    elif original_code:
        snippet = original_code[:4000]

    ec_lines: list[str] = []
    if exploit_context:
        ec_lines.append(f"- exploit_type: {exploit_context.get('exploit_type', '')}")
        ec_lines.append(f"- control_point: {exploit_context.get('control_point', '')}")
        cp = exploit_context.get("critical_step")
        if cp:
            ec_lines.append(f"- critical_step: {cp}")

    # MCP instruction — mandatory for all Tier-3 prompts so that IDE agents
    # can inspect the full repository context before proposing fixes.
    mcp_instruction = (
        "Use MCP to inspect the repository context, trace the vulnerable "
        "source-to-sink path, and implement a safe fix for the finding below. "
        "Do not guess — use MCP tools to read the relevant files, understand "
        "the data flow, and verify your fix covers all reachable code paths."
    )

    # Derive a human-readable stop-reason when not provided explicitly.
    if not autofix_stop_reason:
        autofix_stop_reason = _default_stop_reason(reason)

    # Derive default fix recommendations from the archetype when not provided.
    recs = fix_recommendations or _default_recommendations(archetype, fix_hint)

    # Build a ready-to-paste Cursor/IDE prompt block.
    ide_prompt = _build_ide_prompt(
        title=title,
        source_file=source_file,
        archetype=archetype,
        snippet=snippet,
        fix_hint=fix_hint,
        security_reasoning=security_reasoning,
    )

    parts: list[str] = [
        "## AutoFix Tier 3 — developer assist",
        f"**Reason:** {reason}",
    ]
    if finding_id:
        parts.append(f"**Finding ID:** `{finding_id}`")
    parts += [
        "",
        "### Why AutoFix stopped",
        autofix_stop_reason,
        "",
        f"> {mcp_instruction}",
        "",
        "### Finding",
        f"- **Title:** {title}",
        f"- **Severity:** {sev}",
    ]
    if archetype:
        parts.append(f"- **Archetype:** {archetype}")
    if threat:
        parts.append(f"- **Threat:** {threat}")
    if evidence:
        parts.append(f"- **Evidence:** {evidence}")
    if fix_hint:
        parts.append(f"- **Suggested fix:** {fix_hint}")
    if exploit:
        parts.append(f"- **Exploit summary:** {exploit}")

    parts += [
        "",
        "### Affected file",
        f"`{source_file.as_posix() if source_file else '(unknown)'}`",
    ]

    if ec_lines:
        parts += [
            "",
            "### Exploit context",
            "\n".join(ec_lines),
        ]

    parts += [
        "",
        "### Code context (line-numbered)",
        "```text",
        snippet or "(no snippet — resolve locations or open file manually)",
        "```",
    ]

    if security_reasoning:
        parts += [
            "",
            "### Security reasoning (from simulation analysis)",
            security_reasoning,
        ]

    if simulation_risks:
        parts += [
            "",
            "### Identified risks",
            *[f"- {r}" for r in simulation_risks],
        ]

    parts += [
        "",
        "### Recommended fix steps",
        *[f"{i + 1}. {step}" for i, step in enumerate(recs)],
        "",
        "### Instructions",
        *[f"- {c}" for c in constraints],
        "",
        "Implement the smallest change that removes the vulnerability while keeping tests and contracts intact.",
        "",
        "### MCP guidance",
        mcp_instruction,
        "",
        "---",
        "",
        "### Ready-to-paste IDE prompt",
        "Copy the block below into Cursor, Claude Code, or another IDE agent:",
        "",
        "```",
        ide_prompt,
        "```",
    ]

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _default_stop_reason(strategy: str) -> str:
    """Return a human-readable explanation for common stop reasons."""
    _map = {
        "no_pattern_match": (
            "No deterministic codemod pattern matched this finding, and the LLM "
            "repair loop could not produce a patch that passed simulation verification. "
            "Manual review is required."
        ),
        "ai_assisted_unknown": (
            "AutoFix attempted an LLM-generated patch but the simulation agent "
            "could not confirm it was safe or correct. The patch may be too large, "
            "risky, or require broader architectural changes."
        ),
        "ai_only": (
            "The finding requires AI-assisted patching, but the generated patch "
            "did not pass all safety gates. Manual implementation is needed."
        ),
        "patch_safety_failed": (
            "The generated patch failed a safety check (e.g., removed auth checks, "
            "introduced a secret, or modified unrelated code). A safer patch must "
            "be crafted manually."
        ),
        "large_critical_patch_escalated_to_tier3": (
            "The LLM produced a patch but it was large, targeted a critical/high "
            "severity finding, and simulation confidence was insufficient for "
            "automated merge. Human review with full context is required."
        ),
    }
    for key, explanation in _map.items():
        if key in strategy:
            return explanation
    return (
        f"AutoFix could not produce a safe, reviewable patch for this finding "
        f"(strategy: {strategy!r}). Manual review is required."
    )


def _default_recommendations(archetype: str, fix_hint: str) -> list[str]:
    """Return type-specific recommended steps when none are provided."""
    _archetype_recs: dict[str, list[str]] = {
        "sql_injection": [
            "Replace string interpolation with parameterized queries or your ORM's safe API.",
            "Verify all query variables pass through the parameterization layer.",
            "Run the exploit test to confirm the vulnerability is blocked.",
        ],
        "path_traversal": [
            "Resolve and canonicalize the user-controlled path.",
            "Assert the resolved path starts with the allowed base directory before any I/O.",
            "Ensure directory traversal sequences (../) are rejected after resolution.",
        ],
        "command_injection": [
            "Remove shell=True from subprocess calls and pass arguments as a list.",
            "If shell features are required, escape every user-controlled token explicitly.",
            "Prefer higher-level stdlib functions over raw subprocess when available.",
        ],
        "xss": [
            "Escape output in the correct context (HTML, attribute, JS, URL) at render time.",
            "Avoid rendering raw user input with innerHTML, dangerouslySetInnerHTML, or equivalent.",
            "Use a content security policy (CSP) as an additional layer.",
        ],
        "hardcoded_secret": [
            "Remove the hardcoded value and read it from an environment variable or secrets manager.",
            "Rotate the leaked credential immediately.",
            "Add a pre-commit hook or CI check to prevent future credential leaks.",
        ],
        "insecure_random": [
            "Replace random/math.random with a cryptographically secure PRNG (secrets, os.urandom, etc.).",
            "Ensure all security-sensitive values (tokens, salts, CSRF nonces) use the secure API.",
        ],
        "ssrf": [
            "Validate the destination URL against an allowlist of known-safe hosts/schemas.",
            "Block private IP ranges and cloud metadata endpoints explicitly.",
            "Do not follow redirects to untrusted destinations without re-validating.",
        ],
        "deserialization": [
            "Use a safe deserializer or restrict allowed classes/types during deserialization.",
            "Never deserialize untrusted input with pickle/yaml.load/ObjectInputStream without validation.",
            "Prefer language-agnostic safe formats (JSON, protobuf) for cross-boundary data.",
        ],
    }
    arch_lower = archetype.lower()
    for key, recs in _archetype_recs.items():
        if key in arch_lower:
            return recs
    # Generic fallback
    recs = [
        "Read the affected code, understand the full data flow to the sink.",
        "Apply the minimal fix that neutralizes the vulnerability at its source.",
        "Verify the fix does not change safe/legitimate behavior.",
    ]
    if fix_hint:
        recs.insert(0, f"Apply suggested fix: {fix_hint}")
    return recs


def _build_ide_prompt(
    *,
    title: str,
    source_file: Path | None,
    archetype: str,
    snippet: str,
    fix_hint: str,
    security_reasoning: str,
) -> str:
    """Return a ready-to-paste Cursor / IDE agent prompt."""
    file_ref = f"`{source_file.as_posix()}`" if source_file else "the affected file"
    lines: list[str] = [
        f"Fix the following security vulnerability in {file_ref}.",
        f"Vulnerability: {title}",
    ]
    if archetype:
        lines.append(f"Type: {archetype}")
    if fix_hint:
        lines.append(f"Fix guidance: {fix_hint}")
    if security_reasoning:
        lines.append(f"Security context: {security_reasoning}")
    lines += [
        "",
        "Requirements:",
        "- Fix ONLY this specific vulnerability — do not refactor unrelated code.",
        "- Preserve all existing behavior for valid, non-malicious inputs.",
        "- Do not weaken authentication, authorization, or validation.",
        "- Do not introduce new dependencies unless strictly necessary.",
        "- Keep the change as small and localized as possible.",
        "- Output a minimal unified diff targeting the exact file path above.",
    ]
    if snippet:
        lines += [
            "",
            "Relevant code context:",
            "```",
            snippet[:2000],
            "```",
        ]
    return "\n".join(lines)
