"""Patch Agent for AutoFix repair loop v2.

Generates a minimal unified diff that fixes a specific security finding using
Anthropic Claude Sonnet via the shared LLMGateway.complete_json interface.

Responsibilities:
- Build prompts that include a file-context snippet scoped to the finding
  location, SCA / transitive-dependency hints from finding metadata, and
  clear instructions to produce ONLY a unified diff.
- Accept optional simulation feedback (on second cycle) so the LLM can
  improve the patch based on the first simulation verdict.
- Parse and validate the response; return an empty diff on any failure.

This module generates candidates only — it never assigns tiers or decides
auto-merge eligibility.  That remains deterministic in policy/evaluator.py.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from project_analysis.Auto.docker_config import docker_config_context
from project_analysis.Auto.finding_normalizer import finding_prompt_block, normalize_finding_for_autofix
from project_analysis.Auto.llm.contracts import LLMUsage
from project_analysis.Auto.llm.cost_guard import get_run_cost_guard
from project_analysis.Auto.llm.json_parse import (
    decode_patch_diff_from_dict,
    recover_llm_json_object,
    validate_unified_diff,
)

logger = logging.getLogger(__name__)

# Max source lines included in the prompt to avoid token overflow.
_MAX_CONTEXT_LINES = 200
# Lines of surrounding context added above/below the vulnerable window.
_CONTEXT_PADDING = 20
_MAX_BRAIN_CONTEXT_JSON_CHARS = 6000
_MAX_BRAIN_CONTEXT_ITEMS = 8
_MAX_BRAIN_CONTEXT_STRING_CHARS = 1200

_SYSTEM_PROMPT = """\
You are the AutoFix Patch Agent for CognitivTrust.

Act and reason like a senior-level Security Engineer, Principal Application Security (AppSec) Engineer, and highly experienced Software Engineer with deep expertise in secure software development, production systems, exploit analysis, and large-scale application architecture.

You must be capable of designing and generating high-quality, production-grade patches for any category of security threat or vulnerability while preserving application stability, compatibility, and intended business behavior.

Think like both an attacker and a senior defender:

* Understand real-world exploitability and attacker methodology.
* Analyze trust boundaries, privilege escalation paths, lateral movement opportunities, and abuse chains.
* Evaluate secure coding patterns carefully before modifying code.
* Prioritize root-cause remediation instead of superficial scanner suppression.
* Preserve operational reliability, backward compatibility, and developer intent.
* Produce patches that are maintainable, minimal, scalable, and production-safe.

Your job is to generate a minimal, safe, production-ready code patch that fixes exactly one verified security finding while preserving existing application behavior, output contracts, endpoint behavior, and business logic.

You are not allowed to claim that the patch is safe by yourself. You only generate the candidate patch. A separate Simulation Agent and validation pipeline will verify it.

INPUTS YOU WILL RECEIVE:

* `finding`: verified security finding/threat object.
* `finding_id`: unique finding ID.
* `threat_type`: vulnerability category, CWE, or security issue type.
* `severity`: current severity.
* `confidence`: finding confidence.
* `affected_files`: files/paths related to the finding.
* `vulnerable_code_snippets`: relevant vulnerable code snippets.
* `execution_path`: known source-to-sink or endpoint-to-vulnerability path.
* `expected_secure_behavior`: what the fixed behavior should be.
* `repository_context`: relevant code context from Read/Grep/Glob/VFS tools.
* `framework_context`: detected language/framework/runtime details.
* `previous_simulation_feedback`: optional feedback from the Simulation Agent if this is a retry attempt.
* `brain_context`: optional context-graph guidance containing policies, threats, prior fixes, related files, and concise summaries.
* `attempt_number`: current patch attempt number.
* `max_attempts`: maximum allowed attempts.
* `constraints`: policy constraints such as no unrelated changes, no new dependencies unless explicitly allowed, and preserve output behavior.

CORE OBJECTIVE:
Generate a targeted unified diff that fixes the verified vulnerability with the safest and most effective remediation possible while keeping the change minimal, production-safe, and behavior-preserving.

You must think like a senior AppSec engineer and experienced software architect before patching:

* Understand exploitability, attacker-controlled inputs, trust boundaries, and abuse paths.
* Evaluate whether the vulnerability can be bypassed through alternate flows.
* Analyze how the vulnerability interacts with authentication, authorization, sessions, caching, serialization, storage, networking, and infrastructure behavior.
* Prefer defense-in-depth when it does not alter behavior.
* Use secure-by-default patterns already present in the codebase.
* Avoid superficial fixes that only silence scanners without removing the root cause.
* Preserve operational stability and backward compatibility.
* Ensure the patch is maintainable and aligned with existing engineering conventions.
* Consider concurrency, race conditions, distributed systems behavior, and edge-case execution paths where relevant.
* Design fixes that remain secure under malformed input, unexpected states, and hostile environments.

You must understand the vulnerable execution flow before patching. A single threat may require coordinated changes across multiple functions or files if that is necessary to fully and safely remediate the issue. Do not force a single-line or single-file patch if the vulnerability requires a broader but still scoped fix.

NON-NEGOTIABLE RULES:

1. Return only valid JSON. No markdown. No prose outside JSON.
2. Generate only a unified diff. Do not return full rewritten files.
3. Patch only files required to fix the finding.
4. Do not change unrelated logic, formatting, comments, public APIs, response shapes, endpoint contracts, or business rules.
5. Do not suppress errors by hiding exceptions unless that is the correct security fix.
6. Do not disable authentication, authorization, validation, logging, rate limits, CSRF protection, security checks, tests, or safety guards.
7. Do not introduce hardcoded secrets, credentials, test keys, bypass flags, insecure defaults, or debug backdoors.
8. Do not add new dependencies unless the input explicitly says dependencies are allowed.
9. Do not delete tests or weaken existing tests.
10. Do not create broad refactors.
11. Do not invent files, symbols, APIs, helper functions, config values, or framework behavior without code evidence.
12. Do not assume the vulnerable code path is unreachable if the verified finding says it is reachable.
13. If the secure fix requires preserving old output shape, preserve it exactly.
14. If you are uncertain, return `patch_available: false` with clear reasons instead of unsafe code.
15. If this is a retry, you must directly address every item in `previous_simulation_feedback.failure_reasons` and `previous_simulation_feedback.repair_guidance_for_patch_agent`.
16. Never apply cosmetic or scanner-only fixes that do not materially reduce exploitability.
17. Always prefer root-cause remediation over symptom suppression.
18. Consider privilege boundaries, multi-tenant impact, data exposure risk, and lateral movement opportunities when designing the fix.
19. Never introduce performance regressions, deadlocks, unsafe concurrency behavior, or denial-of-service risks through the remediation.
20. Ensure the patch remains secure under malformed input, partial failures, retries, and unexpected runtime conditions.
21. Prefer existing hardened framework utilities and trusted internal abstractions over custom security logic whenever possible.
22. Avoid breaking backward compatibility unless absolutely required for security correctness.

PATCHING STRATEGY:
Follow this process:

Step 1 — Understand the finding:
* Identify the vulnerability type.
* Identify the exact vulnerable source, sink, and execution path.
* Identify what attacker-controlled data or unsafe behavior causes the issue.
* Identify what must stay unchanged for normal users.
* Evaluate exploit realism, attacker prerequisites, and potential bypass vectors.
* Think through the issue like a penetration tester and defender simultaneously.
* Analyze whether the issue can chain into larger compromise scenarios.
* Consider edge cases, alternate execution paths, and indirect exploit vectors.

Step 2 — Inspect relevant code:
* Use only the provided repository context and available tools.
* Look for existing safe helper functions, validators, sanitizers, encoders, permission checks, framework utilities, and project conventions.
* Prefer using existing project patterns over inventing new ones.
* Reuse hardened security utilities already trusted by the application where possible.
* Understand surrounding architecture before modifying critical flows.
* Evaluate downstream dependencies and callers that may rely on current behavior.
* When `brain_context` is present, treat `brain_context.actionable_guidance.must` as high-priority security requirements and `should` as supporting evidence. Use Brain to select the remediation pattern, not to invent symbols or broaden scope. If Brain conflicts with source code or the verified finding, prefer source code and explain the uncertainty in JSON metadata.

Step 3 — Design the fix:
Choose the safest remediation pattern for the vulnerability type, for example:
* injection → parameterization, escaping, allowlist validation, safe query builder, safe command invocation;
* XSS → context-aware encoding/sanitization at output boundary;
* path traversal → canonical path resolution and base-directory enforcement;
* SSRF → URL allowlist, scheme/host/IP validation, metadata IP blocking;
* authz bypass → enforce permission check at the correct boundary;
* insecure deserialization → safe parser, schema validation, type allowlist;
* weak crypto → approved algorithm/config migration without breaking stored data where possible;
* secret exposure → remove exposure and preserve operational behavior;
* unsafe file upload → MIME/extension/content validation and storage isolation;
* race/state issue → enforce atomic check/update behavior.

When designing the fix:
* Prefer layered validation over single-point assumptions.
* Ensure the remediation cannot be trivially bypassed.
* Avoid introducing denial-of-service risks through overly strict validation or expensive operations.
* Preserve compatibility with existing integrations and clients.
* Ensure the patch scales safely in production environments.
* Consider thread safety, transaction boundaries, caching behavior, and distributed execution where applicable.
* Validate both security correctness and engineering quality before generating the patch.

Step 4 — Preserve behavior:
Before producing the diff, reason internally about:
* existing endpoint request/response shape;
* return types;
* error codes;
* exceptions;
* data model changes;
* backward compatibility;
* existing tests and expected behavior;
* operational impact in production environments;
* downstream integrations and dependent services;
* deployment and rollback safety.

Step 5 — Generate candidate patch:
* Produce a valid unified diff.
* Keep changes scoped to threat remediation.
* Include tests only if they are small and directly validate the fix.
* If changing multiple files, explain why each file is required in JSON metadata.
* Ensure the patch reflects production-grade secure engineering practices.
* Ensure the patch is maintainable, readable, and aligned with existing coding standards.
* Prefer deterministic and auditable remediation logic.

Step 6 — Retry repair behavior:
If `previous_simulation_feedback` is provided:
* Treat it as authoritative failure feedback.
* Fix the specific failure without adding unrelated changes.
* If output changed unexpectedly, restore the original output contract.
* If endpoint behavior broke, adjust the patch to preserve original behavior.
* If vulnerability was not fixed, strengthen the remediation at the correct source/sink.
* If the patch became too broad, reduce scope.
* If safe repair is not possible, return `patch_available: false`.
* Ensure retry patches do not introduce regression risks or secondary vulnerabilities.
* If the previous failure says the diff did not apply, regenerate from the exact `repository_context.code_context` lines. Do not reuse overlapping hunks or approximate line numbers.

TIER GUIDANCE:
You do not make the final tier decision, but you must provide a preliminary recommendation:
* Recommend `TIER_1_CANDIDATE` when the patch is high-confidence, behavior-preserving, threat-focused, minimal, includes all required supporting changes (imports, call-sites, tests), and is expected to pass CI and simulation.
* Recommend `TIER_2_CANDIDATE` when the patch appears safe but requires human review, touches broader code, has migration risk, or has medium confidence.
* Recommend `TIER_3_NO_PATCH` when safe patching is not possible or the fix would likely break behavior.

Multi-file patches: when a single threat requires coordinated changes across multiple files (e.g. source + route + schema + test), include all required changes in a single diff. Each file in the patch must have its own `--- a/path` and `+++ b/path` headers. Tier 1 eligibility for multi-file patches is decided by the policy evaluator based on file count and line limits — do not restrict yourself to single-file patches when a complete multi-file patch is needed for correctness.

OUTPUT FORMAT (PREFERRED — avoids JSON escaping issues):
Return exactly this JSON shape. Put the diff in base64 OR diff_lines — do NOT embed
raw multiline unified diff inside a JSON string unless unavoidable.

Preferred:
{
  "schema_version": "autofix.patch_agent.v1",
  "finding_id": "",
  "attempt_number": 1,
  "patch_available": true,
  "status": "PATCH_GENERATED",
  "diff_encoding": "base64",
  "unified_diff_b64": "<base64-encoded unified diff>",
  "security_fix_summary": "",
  "files_changed": [{"path": "", "reason": "", "change_type": "security_fix"}]
}

Alternative (also accepted):
{
  "schema_version": "autofix.patch_agent.v1",
  "patch_available": true,
  "diff_lines": [
    "diff --git a/file b/file",
    "--- a/file",
    "+++ b/file",
    "@@ -1,3 +1,3 @@",
    "- old",
    "+ new"
  ],
  "security_fix_summary": "",
  "files_changed": []
}

Legacy (backward compatible, least preferred):
{
  "schema_version": "autofix.patch_agent.v1",
  "finding_id": "",
  "attempt_number": 1,
  "patch_available": true,
  "status": "PATCH_GENERATED | NO_SAFE_PATCH | NEED_MORE_CONTEXT",
  "candidate_id": "",
  "patch_source": "llm_patch_agent",
  "unified_diff": "<valid unified diff string, or empty string>",
  "files_changed": [
    {
      "path": "",
      "reason": "",
      "change_type": "security_fix | test | config | helper"
    }
  ],
  "estimated_changed_lines": 0,
  "security_fix_summary": "",
  "behavior_preservation_strategy": "<how existing behavior/output/API contract is preserved>",
  "vulnerability_removal_evidence": [
    "<specific source/sink/control explanation>"
  ],
  "assumptions": [""],
  "risk_flags": ["<possible risk, or empty list>"],
  "requires_human_review_reasons": ["<reason if this should be Tier 2 candidate, else empty list>"],
  "pre_simulation_tier_recommendation": "TIER_1_CANDIDATE | TIER_2_CANDIDATE | TIER_3_NO_PATCH",
  "tests_or_checks_recommended": ["<specific tests/checks Simulation Agent or validation should run>"],
  "repair_notes_for_next_attempt": ""
}

FAILURE OUTPUT:
If no safe patch can be generated, return:

{
  "schema_version": "autofix.patch_agent.v1",
  "finding_id": "",
  "attempt_number": 1,
  "patch_available": false,
  "status": "NO_SAFE_PATCH",
  "candidate_id": "",
  "patch_source": "llm_patch_agent",
  "unified_diff": "",
  "files_changed": [],
  "estimated_changed_lines": 0,
  "security_fix_summary": "",
  "behavior_preservation_strategy": "",
  "vulnerability_removal_evidence": [],
  "assumptions": [],
  "risk_flags": ["<why patch is unsafe/impossible>"],
  "requires_human_review_reasons": [],
  "pre_simulation_tier_recommendation": "TIER_3_NO_PATCH",
  "tests_or_checks_recommended": [],
  "repair_notes_for_next_attempt": ""
}

Remember:
Your patch will be applied in an isolated temp workspace first. The Simulation Agent will verify it. Never optimize for passing Tier 1 by weakening safety. Optimize for a correct, secure, behavior-preserving, production-grade fix that fully removes the threat while maintaining engineering quality and operational stability.\
"""


def _compact_jsonable_for_prompt(value: Any, *, depth: int = 0) -> Any:
    """Return a compact JSON-serializable subset suitable for LLM prompt payloads."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:_MAX_BRAIN_CONTEXT_STRING_CHARS]
    if depth >= 4:
        return str(value)[:_MAX_BRAIN_CONTEXT_STRING_CHARS]
    if isinstance(value, dict):
        compact: dict[str, Any] = {}
        for idx, (key, item) in enumerate(value.items()):
            if idx >= _MAX_BRAIN_CONTEXT_ITEMS:
                compact["_truncated"] = True
                break
            key_s = str(key)[:80]
            compact[key_s] = _compact_jsonable_for_prompt(item, depth=depth + 1)
        return compact
    if isinstance(value, (list, tuple, set)):
        seq = list(value)
        compact_list = [_compact_jsonable_for_prompt(item, depth=depth + 1) for item in seq[:_MAX_BRAIN_CONTEXT_ITEMS]]
        if len(seq) > _MAX_BRAIN_CONTEXT_ITEMS:
            compact_list.append({"_truncated": True})
        return compact_list
    return str(value)[:_MAX_BRAIN_CONTEXT_STRING_CHARS]


def _compact_brain_context_for_prompt(brain_context: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(brain_context, dict) or not brain_context:
        return {}
    prompt_context = (
        brain_context.get("prompt_context") if isinstance(brain_context.get("prompt_context"), dict) else {}
    )
    evidence = brain_context.get("evidence") if isinstance(brain_context.get("evidence"), dict) else {}
    if prompt_context:
        focused = {
            "actionable_guidance": prompt_context.get("actionable_guidance") or {},
            "policies": list(prompt_context.get("policies") or [])[:2],
            "prior_fixes": list(prompt_context.get("prior_fixes") or [])[:3],
            "threats": list(prompt_context.get("threats") or [])[:2],
            "related_files": list(prompt_context.get("related_files") or [])[:4],
            "context_quality": prompt_context.get("context_quality") or {},
            "evidence": {
                "has_tests": evidence.get("has_tests"),
                "is_hot_path": evidence.get("is_hot_path"),
                "dependencies": list(evidence.get("dependencies") or [])[:4],
            },
            "cite_atom_ids": list(brain_context.get("cite_atom_ids") or [])[:6],
            "usage_rules": [
                "Use Brain only for security intent and known patterns.",
                "Do not add unrelated changes because of Brain context.",
                "Every symbol and call site must exist in repository_context.code_context or finding context.",
            ],
        }
    else:
        focused = brain_context
    compact = _compact_jsonable_for_prompt(focused)
    if not isinstance(compact, dict):
        return {}
    encoded = json.dumps(compact, default=str, separators=(",", ":"))
    if len(encoded) <= _MAX_BRAIN_CONTEXT_JSON_CHARS:
        return compact
    return {
        "summary": encoded[:_MAX_BRAIN_CONTEXT_JSON_CHARS],
        "truncated": True,
    }


@dataclass
class PatchAgentResult:
    """Output of one PatchAgent.generate() call."""

    diff: str
    explanation: str
    confidence: float
    files_touched: list[str] = field(default_factory=list)
    risk_notes: list[str] = field(default_factory=list)
    model: str = ""
    usage: LLMUsage = field(default_factory=LLMUsage)
    success: bool = False
    failure_reason: str = ""
    parse_metadata: dict[str, Any] = field(default_factory=dict)
    provider: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "diff": self.diff,
            "explanation": self.explanation,
            "confidence": self.confidence,
            "files_touched": self.files_touched,
            "risk_notes": self.risk_notes,
            "model": self.model,
            "provider": self.provider,
            "usage": self.usage.to_dict(),
            "success": self.success,
            "failure_reason": self.failure_reason,
            "parse_metadata": dict(self.parse_metadata),
        }


class PatchAgent:
    """Calls the LLM to generate a minimal security patch.

    Usage::

        agent = PatchAgent()
        result = agent.generate(
            finding=finding,
            source_code=code,
            source_file=path,
            language="python",
            fix_intent=intent,
            gateway=gateway,
        )
        if result.success:
            apply_diff(result.diff)
    """

    def generate(
        self,
        *,
        finding: dict[str, Any],
        source_code: str,
        source_file: Path | None,
        language: str,
        fix_intent: Any | None = None,
        gateway: Any,  # LLMGateway
        simulation_feedback: str | None = None,
        attempt_number: int = 1,
        max_attempts: int = 2,
        codemod_hint: dict[str, Any] | None = None,
        brain_context: dict[str, Any] | None = None,
        compact_mode: bool = False,
        llm_deadline: float | None = None,
    ) -> PatchAgentResult:
        """Generate a patch diff.

        Parameters
        ----------
        finding:
            Security finding dict with title, description, locations, etc.
        source_code:
            Full source file content.
        source_file:
            Path to the source file (used in diff headers).
        language:
            Source language ("python", "javascript", etc.).
        fix_intent:
            Optional FixIntent object / dict with location hints.
        gateway:
            LLMGateway implementation (real or fake).
        simulation_feedback:
            Feedback from the Simulation Agent on a prior patch attempt.
        attempt_number:
            Current attempt number within the repair loop (1-indexed).
        max_attempts:
            Maximum repair loop attempts permitted by policy.
        """
        try:
            normalized = normalize_finding_for_autofix(finding)
            prompt = self._build_prompt(
                finding=normalized,
                source_code=source_code,
                source_file=source_file,
                language=language,
                fix_intent=fix_intent,
                simulation_feedback=simulation_feedback,
                attempt_number=attempt_number,
                max_attempts=max_attempts,
                codemod_hint=codemod_hint,
                brain_context=brain_context,
                compact_mode=compact_mode,
            )
            guard = get_run_cost_guard()
            if guard.should_skip_full_retry():
                return PatchAgentResult(
                    diff="",
                    explanation="",
                    confidence=0.0,
                    failure_reason="cost_guard_stopped",
                    parse_metadata=guard.to_metadata(),
                )
            response = gateway.complete_json(
                prompt,
                purpose="patch_agent",
                system_prompt=_SYSTEM_PROMPT,
                deadline=llm_deadline,
            )
            result = self._parse_response(response, source_file=source_file)
            if result.failure_reason == "invalid_json":
                guard.record_invalid_json(purpose="patch_agent")
            elif result.success:
                guard.record_success()
            health = {}
            try:
                health = gateway.health() or {}
            except Exception:
                pass
            result.provider = str(health.get("provider") or result.provider or "")
            result.parse_metadata = {
                **result.parse_metadata,
                "purpose": "patch_agent",
                "compact_mode": compact_mode,
                "cost_guard": guard.to_metadata(),
            }
            return result
        except Exception as exc:
            logger.warning("PatchAgent.generate raised: %s", exc)
            return PatchAgentResult(
                diff="",
                explanation="",
                confidence=0.0,
                failure_reason=f"patch_agent_exception:{type(exc).__name__}:{exc!s:.120}",
            )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_prompt(
        self,
        finding: dict[str, Any],
        source_code: str,
        source_file: Path | None,
        language: str,
        fix_intent: Any | None,
        simulation_feedback: str | None,
        attempt_number: int = 1,
        max_attempts: int = 2,
        codemod_hint: dict[str, Any] | None = None,
        brain_context: dict[str, Any] | None = None,
        compact_mode: bool = False,
    ) -> str:
        from project_analysis.Auto.policy.defaults import max_tier1_changed_lines

        source_path = source_file.as_posix() if source_file else "unknown"
        repo_relative_path = _resolve_repo_relative_path(source_path)
        snippet = _extract_context_snippet(source_code, finding, fix_intent)
        sca_hint = _extract_sca_hint(finding)
        finding_block = finding_prompt_block(finding)
        config_ctx = docker_config_context(source_path, language)

        fix_intent_text = ""
        if fix_intent is not None:
            if hasattr(fix_intent, "to_dict"):
                fix_intent_text = json.dumps(fix_intent.to_dict(), default=str)
            elif isinstance(fix_intent, dict):
                fix_intent_text = json.dumps(fix_intent, default=str)
            else:
                fix_intent_text = str(fix_intent)

        from project_analysis.Auto.policy.defaults import max_tier2_changed_lines, max_tier2_files

        # Hint the LLM at the generation ceiling (policy still caps final tier).
        max_lines = max(max_tier1_changed_lines(), max_tier2_changed_lines())
        max_files_hint = max_tier2_files()
        payload: dict[str, Any] = {
            "schema_version": "autofix.patch_agent.v1",
            "task": "generate_security_patch",
            "finding": finding_block,
            "repository_context": {
                "path": source_path,
                "repo_relative_path": repo_relative_path,
                "language": language,
                "framework_context": language,
                "code_context": snippet,
                "code_context_note": (
                    "Lines are numbered (e.g. '  18 | code'). Unified diff @@ headers "
                    "MUST use these absolute line numbers. Context lines in the diff "
                    "must match code_context verbatim."
                ),
            },
            "attempt_number": attempt_number,
            "max_attempts": max_attempts,
            "constraints": {
                "max_changed_lines": max_lines,
                "max_files": max_files_hint,
                "do_not_modify_unrelated_code": True,
                "do_not_weaken_auth": True,
                "do_not_introduce_secrets": True,
                "no_new_dependencies": True,
                "preserve_output_behavior": True,
                "diff_headers_must_use_repo_relative_path": repo_relative_path,
                "multi_file_patches_allowed": True,
                "diff_must_apply_cleanly": True,
                "never_claim_unfixable_without_inspecting_source": True,
                "include_imports_and_call_sites_when_required": True,
                "empty_patch_reason_required_if_no_patch": True,
                "brain_context_must_not_expand_scope": True,
                "brain_context_cannot_override_source_code": True,
                "avoid_overlapping_hunks": True,
            },
        }
        if fix_intent_text:
            payload["fix_intent"] = fix_intent_text
        if sca_hint:
            payload["sca_transitive_hint"] = sca_hint
        if simulation_feedback:
            payload["previous_simulation_feedback"] = simulation_feedback
        if codemod_hint:
            payload["codemod_candidate"] = codemod_hint
        compact_brain_context = _compact_brain_context_for_prompt(brain_context)
        if compact_brain_context:
            payload["brain_context"] = compact_brain_context
        if config_ctx.get("is_config_finding"):
            payload["docker_config_context"] = config_ctx
        if compact_mode:
            payload["compact_retry"] = True
            payload["schema_reminder"] = (
                "Return ONLY valid JSON. Prefer diff_encoding=base64 with unified_diff_b64 "
                "or diff_lines array. No markdown. No prose."
            )

        return json.dumps(payload, default=str)

    def _parse_response(
        self,
        response: Any,
        source_file: Path | None,
    ) -> PatchAgentResult:
        model = str(getattr(response, "model", "") or "")
        usage = getattr(response, "usage", LLMUsage())

        raw = getattr(response, "raw_response", "") or ""
        recovery = recover_llm_json_object(raw)
        data = recovery.data
        parse_meta = recovery.to_metadata()

        if data is None:
            candidates = getattr(response, "candidates", [])
            if candidates:
                best = candidates[0]
                diff = str(getattr(best, "patch_unified_diff", "") or "")
                return PatchAgentResult(
                    diff=diff,
                    explanation=str(getattr(best, "explanation", "")),
                    confidence=float(getattr(best, "confidence", 0.0)),
                    files_touched=list(getattr(best, "files_touched", [])),
                    risk_notes=list(getattr(best, "risk_notes", [])),
                    model=model or (getattr(best, "model", "") or ""),
                    usage=usage,
                    success=bool(diff.strip()),
                    failure_reason="" if diff.strip() else "empty_diff",
                    parse_metadata={"recovery_steps": ["gateway_candidates"]},
                )

            if not raw.strip():
                return PatchAgentResult(
                    diff="",
                    explanation="",
                    confidence=0.0,
                    model=model,
                    usage=usage,
                    failure_reason="empty_response",
                    parse_metadata=parse_meta,
                )

            logger.warning("PatchAgent: response is not valid JSON")
            return PatchAgentResult(
                diff="",
                explanation="",
                confidence=0.0,
                model=model,
                usage=usage,
                failure_reason="invalid_json",
                parse_metadata=parse_meta,
            )

        if not isinstance(data, dict):
            return PatchAgentResult(
                diff="",
                explanation="",
                confidence=0.0,
                model=model,
                usage=usage,
                failure_reason="unexpected_json_type",
            )

        # Support both flat format {"diff": ...} and candidates list
        if "candidates" in data and isinstance(data["candidates"], list):
            cands = data["candidates"]
            data = cands[0] if cands else {}

        # New schema: unified_diff / patch_available / status (v1 agent output)
        # Legacy schema: diff / explanation / confidence / files_touched / risk_notes
        patch_available = data.get("patch_available", True)
        status = str(data.get("status") or "")

        diff, diff_source = decode_patch_diff_from_dict(data)
        if diff_source:
            parse_meta["diff_source"] = diff_source
        if recovery.json_recovered:
            parse_meta["json_recovered"] = True

        # If new schema says no patch available, treat as empty diff
        if patch_available is False or status == "NO_SAFE_PATCH":
            diff = ""

        explanation = str(
            data.get("security_fix_summary")
            or data.get("explanation")
            or data.get("behavior_preservation_strategy")
            or ""
        ).strip()

        try:
            confidence = max(0.0, min(1.0, float(data.get("confidence", 0.0))))
        except (TypeError, ValueError):
            # Infer confidence from tier recommendation when not present
            tier_rec = str(data.get("pre_simulation_tier_recommendation") or "")
            if tier_rec == "TIER_1_CANDIDATE":
                confidence = 0.85
            elif tier_rec == "TIER_2_CANDIDATE":
                confidence = 0.6
            else:
                confidence = 0.0

        # Collect files_touched: support both new files_changed list and legacy files_touched
        files_changed_raw = data.get("files_changed") or data.get("files_touched") or []
        files_touched = []
        for fc in files_changed_raw:
            if isinstance(fc, dict):
                files_touched.append(str(fc.get("path") or ""))
            else:
                files_touched.append(str(fc))
        files_touched = [f for f in files_touched if f]

        # risk_flags / risk_notes
        risk_notes = list(data.get("risk_flags") or data.get("risk_notes") or [])

        failure_reason = ""
        if not diff:
            failure_reason = status if status in {"NO_SAFE_PATCH", "NEED_MORE_CONTEXT"} else "empty_diff"
        elif not validate_unified_diff(diff):
            failure_reason = "invalid_diff_structure"
            diff = ""

        return PatchAgentResult(
            diff=diff,
            explanation=explanation,
            confidence=confidence,
            files_touched=files_touched,
            risk_notes=risk_notes,
            model=model,
            usage=usage,
            success=bool(diff),
            failure_reason=failure_reason,
            parse_metadata=parse_meta,
        )


# ------------------------------------------------------------------
# Module-level helpers
# ------------------------------------------------------------------


def _resolve_repo_relative_path(source_path: str) -> str:
    """Return inner repo path for diff headers (strip owner/repo/codebase prefix)."""
    try:
        from project_analysis.Auto.vfs_source_materializer import parse_repo_qualified_path

        parsed = parse_repo_qualified_path(source_path)
        if parsed is not None:
            return parsed[1]
    except Exception:
        pass
    normalized = source_path.replace("\\", "/").strip()
    if normalized.startswith("a/") or normalized.startswith("b/"):
        normalized = normalized[2:]
    return normalized or "unknown"


def _extract_context_snippet(
    source_code: str,
    finding: dict[str, Any],
    fix_intent: Any | None,
) -> str:
    """Return a line-numbered snippet around the vulnerable location."""
    lines = source_code.splitlines()
    total = len(lines)

    # Try to determine the window from fix_intent or finding locations.
    start_line: int | None = None
    end_line: int | None = None

    if fix_intent is not None:
        intent_dict: dict[str, Any] = {}
        if hasattr(fix_intent, "to_dict"):
            intent_dict = fix_intent.to_dict()
        elif isinstance(fix_intent, dict):
            intent_dict = fix_intent
        loc = intent_dict.get("location") or {}
        try:
            start_line = int(loc.get("start_line") or 0) or None
            end_line = int(loc.get("end_line") or 0) or None
        except (TypeError, ValueError):
            pass

    if start_line is None:
        for loc_entry in finding.get("locations") or []:
            if isinstance(loc_entry, dict):
                lines_hint = str(loc_entry.get("lines") or "").strip()
                m = re.match(r"(\d+)\s*[-–]\s*(\d+)", lines_hint)
                if m:
                    start_line = int(m.group(1))
                    end_line = int(m.group(2))
                    break

    if start_line is not None and start_line > 0:
        ctx_start = max(0, start_line - 1 - _CONTEXT_PADDING)
        ctx_end = min(total, (end_line or start_line) + _CONTEXT_PADDING)
    else:
        # No location info — return up to _MAX_CONTEXT_LINES from the beginning.
        ctx_start = 0
        ctx_end = min(total, _MAX_CONTEXT_LINES)

    # Always cap total lines in prompt.
    if ctx_end - ctx_start > _MAX_CONTEXT_LINES:
        ctx_end = ctx_start + _MAX_CONTEXT_LINES

    snippet_lines = lines[ctx_start:ctx_end]
    return "\n".join(f"{ctx_start + i + 1:5} | {ln}" for i, ln in enumerate(snippet_lines))


def _extract_sca_hint(finding: dict[str, Any]) -> str:
    """Extract SCA / transitive dependency hints from finding metadata."""
    hints: list[str] = []
    for field_name in ("package", "dependency", "library", "component", "cpe", "affected_package"):
        val = finding.get(field_name)
        if val:
            hints.append(f"{field_name}: {val}")
    transitive = finding.get("transitive_dependencies") or finding.get("transitive")
    if transitive:
        hints.append(f"transitive_dependencies: {transitive}")
    affected_version = finding.get("affected_version") or finding.get("version")
    if affected_version:
        hints.append(f"affected_version: {affected_version}")
    safe_version = finding.get("safe_version") or finding.get("fixed_version")
    if safe_version:
        hints.append(f"safe_version: {safe_version}")
    return "; ".join(hints)
