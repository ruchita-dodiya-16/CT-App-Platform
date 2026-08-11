"""Robust JSON parsing for LLM agent responses.

LLM outputs frequently include markdown fences, leading prose, truncated
objects, or multiline string values with unescaped control characters (especially
``unified_diff``).  Agents should use :func:`parse_llm_json_object` or
:func:`recover_llm_json_object` instead of raw ``json.loads``.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)
_DIFF_FENCE_RE = re.compile(r"```(?:diff)?\s*([\s\S]*?)```", re.IGNORECASE)
_UNIFIED_DIFF_HEADER_RE = re.compile(r"^diff --git |^--- a/|^--- /", re.MULTILINE)


@dataclass
class JsonRecoveryResult:
    """Outcome of parsing/recovering an LLM JSON object."""

    data: dict[str, Any] | None
    json_recovered: bool = False
    recovery_steps: list[str] = field(default_factory=list)
    recovered_diff: str = ""
    diff_source: str = ""

    def to_metadata(self) -> dict[str, Any]:
        return {
            "json_recovered": self.json_recovered,
            "recovery_steps": list(self.recovery_steps),
            "diff_recovered": bool(self.recovered_diff.strip()),
            "diff_source": self.diff_source or None,
        }


def strip_markdown_fence(text: str) -> str:
    """Remove optional ```json fences from an LLM response."""
    body = (text or "").strip()
    if not body.startswith("```"):
        return body
    body = _FENCE_RE.sub("", body).strip()
    return body


def parse_llm_json_object(raw: str) -> dict[str, Any] | None:
    """Parse a JSON object from an LLM response.

    Attempts, in order:
    1. Direct ``json.loads`` after fence stripping.
    2. Largest balanced ``{...}`` substring in the text.
    3. Same substring after escaping raw control chars inside JSON strings.
    """
    return recover_llm_json_object(raw).data


def recover_llm_json_object(raw: str) -> JsonRecoveryResult:
    """Parse JSON with explicit recovery metadata for audit trails."""
    result = JsonRecoveryResult(data=None)
    if not raw or not raw.strip():
        result.recovery_steps.append("empty_response")
        return result

    text = strip_markdown_fence(raw)
    attempts: list[tuple[str, str]] = [("direct", text)]
    balanced = _extract_balanced_object(text)
    if balanced and balanced != text:
        attempts.append(("balanced_object", balanced))

    for step_name, candidate in attempts:
        for variant_name, payload in (
            ("raw", candidate),
            ("escaped_strings", _escape_control_chars_in_strings(candidate)),
        ):
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                result.data = data
                if step_name != "direct" or variant_name != "raw":
                    result.json_recovered = True
                    result.recovery_steps.append(f"{step_name}:{variant_name}")
                else:
                    result.recovery_steps.append("direct_parse")
                return result

    # Salvage string fields from broken JSON — check all diff field variants.
    for field_name in (
        "unified_diff",
        "patch_unified_diff",
        "unified_diff_b64",
        "patch_unified_diff_b64",
        "diff",
    ):
        raw_field = extract_json_string_field(raw, field_name)
        if not raw_field:
            continue
        # Decode base64 variants first.
        if field_name.endswith("_b64"):
            diff, ok = _decode_base64_diff(raw_field)
            if not ok or not diff.strip():
                continue
        else:
            diff = raw_field.strip()
        if diff.strip():
            result.data = {
                "patch_available": True,
                "unified_diff": diff.strip(),
                "security_fix_summary": "",
            }
            result.json_recovered = True
            result.recovered_diff = diff.strip()
            result.diff_source = f"field_extraction:{field_name}"
            result.recovery_steps.append(result.diff_source)
            return result

    # diff_lines array: try to extract `"diff_lines": ["line1", "line2", ...]`
    diff = _extract_diff_lines_array(raw)
    if diff.strip():
        result.data = {
            "patch_available": True,
            "unified_diff": diff.strip(),
            "security_fix_summary": "",
        }
        result.json_recovered = True
        result.recovered_diff = diff.strip()
        result.diff_source = "diff_lines_array"
        result.recovery_steps.append("diff_lines_array")
        return result

    # Raw unified diff block fallback.
    diff = extract_unified_diff_block(raw)
    if diff.strip():
        result.data = {
            "patch_available": True,
            "unified_diff": diff.strip(),
            "security_fix_summary": "",
        }
        result.json_recovered = True
        result.recovered_diff = diff.strip()
        result.diff_source = "raw_diff_block"
        result.recovery_steps.append("raw_diff_block")
        return result

    result.recovery_steps.append("parse_failed")
    return result


def extract_unified_diff_block(raw: str) -> str:
    """Extract a unified diff from fenced or bare diff blocks in raw text."""
    if not raw:
        return ""
    text = strip_markdown_fence(raw)
    m = _DIFF_FENCE_RE.search(text)
    if m:
        candidate = m.group(1).strip()
        if validate_unified_diff(candidate):
            return candidate

    # Bare diff starting at first --- or diff --git line.
    for marker in ("diff --git", "--- a/", "--- /", "--- "):
        idx = text.find(marker)
        if idx >= 0:
            candidate = text[idx:].strip()
            if validate_unified_diff(candidate):
                return candidate
    return ""


def decode_patch_diff_from_dict(data: dict[str, Any]) -> tuple[str, str]:
    """Decode unified diff from agent output dict.

    Returns (diff, source_label).  Prefers base64 and diff_lines over legacy
    unified_diff string field.
    """
    if not isinstance(data, dict):
        return "", ""

    encoding = str(data.get("diff_encoding") or "").lower().strip()
    b64 = data.get("unified_diff_b64") or data.get("patch_unified_diff_b64")
    if b64 and (encoding == "base64" or encoding == ""):
        decoded, ok = _decode_base64_diff(str(b64))
        if ok and decoded.strip():
            return decoded.strip(), "base64"

    diff_lines = data.get("diff_lines")
    if isinstance(diff_lines, list) and diff_lines:
        joined = "\n".join(str(ln).rstrip("\n") for ln in diff_lines).strip()
        if validate_unified_diff(joined):
            return joined, "diff_lines"

    for key in ("unified_diff", "diff", "patch_unified_diff"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip(), f"legacy:{key}"
    return "", ""


def validate_unified_diff(diff: str) -> bool:
    """Minimal structural validation for a unified diff."""
    if not diff or not diff.strip():
        return False
    lines = diff.strip().splitlines()
    if not lines:
        return False
    has_minus = any(ln.startswith("---") for ln in lines)
    has_plus = any(ln.startswith("+++") for ln in lines)
    has_hunk = any(ln.startswith("@@") for ln in lines)
    has_change = any(ln.startswith(("+", "-")) and not ln.startswith(("+++", "---")) for ln in lines)
    if _UNIFIED_DIFF_HEADER_RE.search(diff):
        return has_minus and has_plus and (has_hunk or has_change)
    return has_minus and has_plus


def extract_json_string_field(raw: str, field: str) -> str | None:
    """Best-effort extraction of a string field from broken/truncated JSON."""
    if not raw or not field:
        return None
    text = strip_markdown_fence(raw)
    pattern = rf'"{re.escape(field)}"\s*:\s*"'
    match = re.search(pattern, text)
    if not match:
        return None

    i = match.end()
    chars: list[str] = []
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            chars.append(ch)
            chars.append(text[i + 1])
            i += 2
            continue
        if ch == '"':
            break
        chars.append(ch)
        i += 1

    if not chars and i >= len(text):
        tail = text[match.end() :]
        stop = re.search(r'"\s*,\s*"[A-Za-z_]+"\s*:', tail)
        segment = tail[: stop.start()] if stop else tail
        segment = segment.rstrip('", \n\r\t')
        if segment:
            return _unescape_json_string(segment)

    if not chars:
        return None
    return _unescape_json_string("".join(chars))


def _decode_base64_diff(value: str) -> tuple[str, bool]:
    try:
        raw = (value or "").strip()
        if not raw:
            return "", False
        decoded = base64.b64decode(raw, validate=False)
        text = decoded.decode("utf-8", errors="replace")
        return text, validate_unified_diff(text)
    except (binascii.Error, ValueError):
        return "", False


def _extract_balanced_object(text: str) -> str | None:
    start = text.find("{")
    if start < 0:
        return None

    depth = 0
    in_string = False
    escape = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if escape:
            escape = False
            continue
        if in_string:
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : idx + 1]
    return None


def _escape_control_chars_in_strings(text: str) -> str:
    """Escape raw newlines/tabs inside JSON string literals."""
    out: list[str] = []
    in_string = False
    escape = False
    for ch in text:
        if escape:
            out.append(ch)
            escape = False
            continue
        if in_string:
            if ch == "\\":
                out.append(ch)
                escape = True
                continue
            if ch == '"':
                out.append(ch)
                in_string = False
                continue
            if ch == "\n":
                out.append("\\n")
                continue
            if ch == "\r":
                out.append("\\r")
                continue
            if ch == "\t":
                out.append("\\t")
                continue
            out.append(ch)
            continue
        out.append(ch)
        if ch == '"':
            in_string = True
    return "".join(out)


def extract_diff_from_raw(text: str) -> str:
    """Last-resort diff extractor when JSON parsing has completely failed.

    Tries, in order:
    1. ``decode_patch_diff_from_dict`` on any partial JSON object found.
    2. ``extract_unified_diff_block`` (fenced or bare diff).
    3. Any line sequence that looks like a unified diff hunk.

    Returns an empty string when nothing is found.
    """
    if not text:
        return ""

    # Try to decode any partial JSON first.
    partial = _extract_balanced_object(strip_markdown_fence(text))
    if partial:
        try:
            data = json.loads(partial)
            if isinstance(data, dict):
                diff, _ = decode_patch_diff_from_dict(data)
                if diff.strip():
                    return diff.strip()
        except json.JSONDecodeError:
            pass

    # Fenced or bare diff block.
    diff = extract_unified_diff_block(text)
    if diff.strip():
        return diff.strip()

    # Fallback: scan for any hunk header line and grab the surrounding block.
    lines = text.splitlines()
    hunk_idxs = [i for i, ln in enumerate(lines) if ln.startswith("@@")]
    if hunk_idxs:
        start = hunk_idxs[0]
        # Walk back to find --- / +++ headers.
        for j in range(start - 1, max(start - 5, -1), -1):
            if lines[j].startswith(("---", "diff --git")):
                start = j
                break
        candidate = "\n".join(lines[start:])
        if validate_unified_diff(candidate):
            return candidate.strip()

    return ""


def _extract_diff_lines_array(raw: str) -> str:
    """Extract a ``diff_lines`` JSON array from raw text and join into a diff string.

    Works even when the surrounding JSON is broken, as long as the array itself
    is syntactically valid.
    """
    if not raw:
        return ""
    pattern = re.compile(r'"diff_lines"\s*:\s*(\[[^\]]*\])', re.DOTALL)
    m = pattern.search(raw)
    if not m:
        return ""
    try:
        lines_list = json.loads(m.group(1))
    except json.JSONDecodeError:
        return ""
    if not isinstance(lines_list, list):
        return ""
    joined = "\n".join(str(ln).rstrip("\n") for ln in lines_list).strip()
    return joined if validate_unified_diff(joined) else ""


def _unescape_json_string(value: str) -> str:
    try:
        return json.loads(f'"{value}"')
    except json.JSONDecodeError:
        return (
            value.replace("\\n", "\n")
            .replace("\\r", "\r")
            .replace("\\t", "\t")
            .replace('\\"', '"')
            .replace("\\\\", "\\")
        )
