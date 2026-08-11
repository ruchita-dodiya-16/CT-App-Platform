from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from dotenv import load_dotenv

logger = logging.getLogger(__name__)
load_dotenv()


class ClaudeAIReasoner:
    """
        You are a security-focused code patch generator.

    STRICT RULES:

    * Return ONLY valid JSON with keys: diff, explanation, confidence
    * Diff MUST be unified diff format; may span multiple related files when needed
    * DO NOT rewrite entire files
    * DO NOT modify unrelated code
    * DO NOT introduce new dependencies unless absolutely required
    * DO NOT change business logic
    * ONLY fix the specific vulnerability

    CONSTRAINTS:

    * Only modify lines related to the vulnerability
    * If unsure → return empty diff

    VALIDATION AWARE:

    * Code must remain syntactically valid
    * Required imports must be included if used

    INPUT:
    Language: {language}
    File path: {file_path}

    Vulnerability:
    {vulnerability_description}

    File snippet:
    {snippet}

    OUTPUT FORMAT:
    {
    "diff": "...",
    "explanation": "...",
    "confidence": 0.0-1.0
    }

    """

    async def generate_patch_with_ai(self, finding: dict[str, Any], file_content: str) -> dict[str, Any] | None:
        """Generate minimal diff suggestion with strict guardrails."""
        return await self._generate_patch_via_llm_router(finding=finding, file_content=file_content)

    async def _generate_patch_via_llm_router(self, finding: dict[str, Any], file_content: str) -> dict[str, Any] | None:
        """Generate patch via llm_router — the only execution path."""
        from ai_runtime import llm_router
        from ai_runtime.schemas import LLMCallMetadata

        language = str(finding.get("_autofix_language", "python"))
        file_path = str(finding.get("_autofix_file_path", "target_file"))
        snippet = _extract_file_snippet(file_content=file_content, finding=finding)
        fix_intent = finding.get("_fix_intent")
        intent_block = ""
        if isinstance(fix_intent, dict) and fix_intent:
            intent_block = f"\nFixIntent:\n{json.dumps(fix_intent, indent=2)[:4000]}\n"
        vulnerability_description = (
            f"Title: {finding.get('title', '')}\n"
            f"Archetype: {finding.get('archetype', '')}\n"
            f"Description: {finding.get('threat_description', '')}\n"
            f"Evidence: {finding.get('evidence', '')}\n"
            f"Fix hint: {finding.get('fix', '')}"
            f"{intent_block}"
        )
        prompt = (
            "Return JSON only with keys: diff, explanation, confidence.\n"
            "Confidence must be a float in range 0.0-1.0.\n"
            "ONLY return minimal diff, do not rewrite entire files.\n"
            "Diff must be valid unified diff format. Multi-file patches are allowed when required.\n"
            f"Language: {language}\n"
            f"Target file path: {file_path}\n"
            "Vulnerability description:\n"
            f"{vulnerability_description}\n"
            "Exact file snippet:\n"
            f"{snippet[:5000]}"
        )
        meta = LLMCallMetadata(
            feature_name="autofix",
            agent_key="autofix_patch_generator",
            pipeline_stage="patch_generation",
            purpose="Generate minimal security fix patch for vulnerability",
        )
        try:
            response = await llm_router.structured(
                "patch_generator",
                [{"role": "user", "content": prompt}],
                metadata=meta,
            )
            parsed = _extract_json(response.content)
            if not parsed:
                return None
            return _guard_ai_output(parsed=parsed, finding=finding)
        except Exception as exc:
            logger.warning("AI reasoner (llm_router) failed: %s", exc)
        return None

    def generate_patch_with_ai_sync(self, finding: dict[str, Any], file_content: str) -> dict[str, Any] | None:
        return asyncio.run(self.generate_patch_with_ai(finding=finding, file_content=file_content))


def _extract_json(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    body = text.strip()
    if body.startswith("```"):
        body = re.sub(r"^```(?:json)?\s*", "", body)
        body = re.sub(r"\s*```$", "", body)
    try:
        data = json.loads(body)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def _guard_ai_output(parsed: dict[str, Any], finding: dict[str, Any]) -> dict[str, Any] | None:
    diff = str(parsed.get("diff", "")).strip()
    explanation = str(parsed.get("explanation", "")).strip()
    confidence_raw = parsed.get("confidence", 0.0)
    try:
        confidence = float(confidence_raw)
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    if not diff:
        return None
    changed_lines = _count_changed_lines(diff)
    # Use env-configured limit (default 150); never allow unbounded output
    try:
        _max_lines = max(1, int(os.getenv("AUTOFIX_TIER1_MAX_CHANGED_LINES", "150")))
    except ValueError:
        _max_lines = 150
    if changed_lines > _max_lines:
        return None
    if not _touches_related_code(diff=diff, finding=finding):
        return None
    return {
        "diff": diff,
        "explanation": explanation,
        "confidence": confidence,
        "changed_lines": changed_lines,
    }


def _count_changed_lines(diff: str) -> int:
    count = 0
    for line in diff.splitlines():
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith("+") or line.startswith("-"):
            count += 1
    return count


def _strip_diff_line_body(body: str) -> str:
    """Remove comment-only noise so keyword stuffing in `# ...` cannot satisfy relevance checks."""
    s = body.strip()
    if not s:
        return ""
    if s.lstrip().startswith("#"):
        return ""
    if re.match(r"^\s*//", s):
        return ""
    if "/*" in s:
        s = re.sub(r"/\*.*?\*/", "", s, flags=re.DOTALL)
    if "#" in s:
        idx = s.find("#")
        if idx > 0 and s[idx - 1].isspace():
            s = s[: idx - 1].rstrip()
    if "//" in s:
        idx = s.find("//")
        if idx > 0 and s[idx - 1].isspace():
            s = s[: idx - 1].rstrip()
    return s.strip()


def _touches_related_code(diff: str, finding: dict[str, Any]) -> bool:
    pieces: list[str] = []
    for line in diff.splitlines():
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith("+") or line.startswith("-"):
            cleaned = _strip_diff_line_body(line[1:])
            if cleaned:
                pieces.append(cleaned.lower())
    changed_payload = "\n".join(pieces)
    if not changed_payload.strip():
        return False
    candidates = " ".join(
        [
            str(finding.get("title", "")),
            str(finding.get("archetype", "")),
            str(finding.get("threat_description", "")),
            str(finding.get("evidence", "")),
            str(finding.get("fix", "")),
        ]
    ).lower()
    tokens = {token for token in re.findall(r"[a-zA-Z_]{4,}", candidates) if token not in _STOPWORDS}
    if not tokens:
        return True
    return any(token in changed_payload for token in tokens)


def _extract_file_snippet(file_content: str, finding: dict[str, Any]) -> str:
    locations = finding.get("locations") or []
    if not locations:
        return file_content[:5000]
    lines_hint = str(locations[0].get("lines", "")).strip()
    match = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", lines_hint)
    if not match:
        return file_content[:5000]
    start = max(1, int(match.group(1)) - 8)
    end = int(match.group(2)) + 8
    lines = file_content.splitlines()
    sliced = lines[start - 1 : end]
    return "\n".join(sliced)


_STOPWORDS = {
    "with",
    "from",
    "this",
    "that",
    "into",
    "move",
    "only",
    "return",
    "minimal",
    "file",
    "path",
    "line",
    "lines",
    "code",
    "vulnerability",
    "suggestion",
    "fix",
}
