"""Source Locator — discover source files for findings that lack explicit file_path.

When a finding has no structured ``file_path`` or ``locations[].file`` that the
standard ``AutoFixSourceReader`` can resolve, the Source Locator searches the VFS
using evidence text, symbols, route names, function names, CWE/category, and code
snippets to produce candidate file paths with confidence scores.

Confidence tiers
----------------
- >= 0.75  "resolved"          → Patch Agent allowed; Tier 1/2 per policy
- 0.50–0.74 "medium_confidence" → Patch Agent allowed; tier capped at 2
- <  0.50  "unresolved"        → Tier 3 with source_unresolved reason

The locator is deterministic (no LLM calls).  It runs synchronously by wrapping
async VFS tools in the project's existing event loop.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

_STATUS_RESOLVED = "resolved"
_STATUS_MEDIUM = "medium_confidence"
_STATUS_UNRESOLVED = "unresolved"


@dataclass
class SourceResolution:
    """Result of source file discovery for a finding."""

    status: str  # "resolved" | "medium_confidence" | "unresolved"
    confidence: float
    candidates: list[dict[str, Any]] = field(default_factory=list)
    primary_path: str | None = None
    primary_source: Any | None = None  # AutoFixSourceContext when resolved

    def to_metadata(self) -> dict[str, Any]:
        return {
            "source_resolution_status": self.status,
            "source_resolution_confidence": round(self.confidence, 3),
            "source_resolution_candidates": self.candidates[:5],
        }


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def locate_source(
    finding: dict[str, Any],
    project_id: int,
    source_reader: Any,  # AutoFixSourceReader
    repo_full_name: str = "",
) -> SourceResolution:
    """Try to find source files for a finding that has no resolved path.

    Parameters
    ----------
    finding:
        Normalized finding dict.
    project_id:
        Used for VFS context lookup.
    source_reader:
        ``AutoFixSourceReader`` instance — called first to check standard path
        hints; if it already resolves, confidence=1.0 is returned immediately.
    repo_full_name:
        ``"owner/repo"`` used for VFS searches.  If empty, derived from finding.
    """
    # --- Step 1: Try the standard reader first ---
    try:
        ctx = source_reader.read(finding)
        if ctx is not None:
            path = str(ctx.path_inside_repo or "")
            return SourceResolution(
                status=_STATUS_RESOLVED,
                confidence=1.0,
                candidates=[{"path": path, "confidence": 1.0, "match_reason": "standard_reader"}],
                primary_path=path,
                primary_source=ctx,
            )
    except Exception:
        pass

    # --- Step 2: Extract search terms from the finding ---
    terms = _extract_search_terms(finding)
    if not terms:
        return SourceResolution(status=_STATUS_UNRESOLVED, confidence=0.0)

    # --- Step 3: VFS search ---
    repo = repo_full_name or _derive_repo(finding)
    if not repo:
        return SourceResolution(status=_STATUS_UNRESOLVED, confidence=0.0)

    candidates = _vfs_search(project_id, repo, terms)

    # --- Step 4: Score and threshold ---
    if not candidates:
        return SourceResolution(status=_STATUS_UNRESOLVED, confidence=0.0)

    # Sort descending by confidence.
    candidates.sort(key=lambda c: c["confidence"], reverse=True)
    best = candidates[0]
    conf = best["confidence"]

    if conf >= 0.75:
        # Try to materialize the primary candidate.
        primary_source = _try_read_candidate(best["path"], finding, source_reader)
        return SourceResolution(
            status=_STATUS_RESOLVED,
            confidence=conf,
            candidates=candidates,
            primary_path=best["path"],
            primary_source=primary_source,
        )
    elif conf >= 0.50:
        primary_source = _try_read_candidate(best["path"], finding, source_reader)
        return SourceResolution(
            status=_STATUS_MEDIUM,
            confidence=conf,
            candidates=candidates,
            primary_path=best["path"],
            primary_source=primary_source,
        )
    else:
        return SourceResolution(
            status=_STATUS_UNRESOLVED,
            confidence=conf,
            candidates=candidates,
        )


# ---------------------------------------------------------------------------
# Search term extraction
# ---------------------------------------------------------------------------


def _extract_search_terms(finding: dict[str, Any]) -> list[str]:
    """Extract candidate search tokens from a finding."""
    terms: list[str] = []
    seen: set[str] = set()

    def _add(t: str) -> None:
        t = t.strip()
        if t and t not in seen and len(t) >= 3:
            seen.add(t)
            terms.append(t)

    # Function/symbol names from various fields.
    for key in ("symbol", "function", "function_name", "method", "endpoint", "route"):
        v = finding.get(key)
        if v and isinstance(v, str):
            _add(v)

    # Execution path: extract the sink component (last segment often most specific).
    for key in ("execution_path", "source_sink_path", "dataflow_path"):
        v = finding.get(key)
        if v and isinstance(v, str):
            parts = re.split(r"[\s→\->]+", v)
            for p in parts[-3:]:
                sym = re.sub(r"[^a-zA-Z0-9_.]", "", p)
                if len(sym) >= 4:
                    _add(sym)

    # Evidence text: extract identifiers that look like function/class names.
    evidence = finding.get("evidence") or {}
    evidence_text = ""
    if isinstance(evidence, dict):
        evidence_text = str(evidence.get("description") or evidence.get("text") or "")
    elif isinstance(evidence, str):
        evidence_text = evidence
    for token in re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]{3,}\b", evidence_text):
        if not _is_common_word(token):
            _add(token)

    # CWE / category — useful for glob patterns.
    for key in ("threat_type", "category", "archetype", "type"):
        v = finding.get(key)
        if v and isinstance(v, str):
            _add(v.lower())

    # Description: first sentence may contain file or function clues.
    desc = str(finding.get("threat_description") or finding.get("description") or "")
    if desc:
        snippet = desc[:200]
        for token in re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]{3,}\b", snippet):
            if not _is_common_word(token):
                _add(token)

    # API/route path patterns like "/api/v1/users".
    for key in ("route", "api_path", "url_path"):
        v = finding.get(key)
        if v and isinstance(v, str):
            _add(v)

    return terms[:20]  # cap to avoid excessive VFS calls


_COMMON_WORDS = frozenset(
    {
        "function", "method", "class", "import", "from", "return", "returns",
        "const", "this", "that", "with", "when", "then", "else",
        "true", "false", "null", "none", "self", "async", "await",
        "error", "data", "result", "value", "name", "type", "list",
        "dict", "object", "string", "number", "boolean", "array",
        "the", "and", "for", "are", "not", "have", "been",
    }
)


def _is_common_word(word: str) -> bool:
    return word.lower() in _COMMON_WORDS


# ---------------------------------------------------------------------------
# VFS search
# ---------------------------------------------------------------------------


def _vfs_search(project_id: int, repo: str, terms: list[str]) -> list[dict[str, Any]]:
    """Run VFS glob/grep searches synchronously and score results."""
    try:
        loop = _get_event_loop()
        return loop.run_until_complete(_vfs_search_async(project_id, repo, terms))
    except Exception as exc:
        logger.debug("source_locator VFS search failed: %s", exc)
        return []


async def _vfs_search_async(
    project_id: int, repo: str, terms: list[str]
) -> list[dict[str, Any]]:
    from project_analysis.vfs_tools import vfs_glob, vfs_grep

    score_map: dict[str, float] = {}
    reason_map: dict[str, str] = {}

    # Grep for the most specific symbols (first 5 terms).
    for term in terms[:5]:
        # Skip very generic short terms.
        if len(term) < 5:
            continue
        try:
            result = await vfs_grep(
                project_id,
                repo,
                pattern=re.escape(term),
                file_glob="*.{py,ts,tsx,js,jsx,java,go,rb,php,cs,rs}",
            )
            if result and not result.startswith("ERROR"):
                for line in result.splitlines():
                    # Format: "path:line: content"
                    parts = line.split(":", 2)
                    if len(parts) >= 2:
                        path = parts[0].strip()
                        if path:
                            prev = score_map.get(path, 0.0)
                            # Exact symbol match in grep → high signal.
                            score_map[path] = min(1.0, prev + 0.30)
                            reason_map[path] = f"grep_match:{term}"
        except Exception:
            pass

    # Glob for files matching common route/controller naming patterns.
    for term in terms[:3]:
        safe = re.sub(r"[^a-zA-Z0-9_]", "", term).lower()
        if len(safe) < 4:
            continue
        for pattern in (f"**/*{safe}*", f"**/{safe}.py", f"**/{safe}.ts", f"**/{safe}.js"):
            try:
                result = await vfs_glob(project_id, repo, pattern)
                if result and not result.startswith("ERROR"):
                    for path in result.splitlines():
                        path = path.strip()
                        if path:
                            prev = score_map.get(path, 0.0)
                            score_map[path] = min(1.0, prev + 0.20)
                            if path not in reason_map:
                                reason_map[path] = f"glob_match:{pattern}"
            except Exception:
                pass

    candidates = [
        {"path": path, "confidence": round(conf, 3), "match_reason": reason_map.get(path, "")}
        for path, conf in score_map.items()
    ]
    return candidates


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _derive_repo(finding: dict[str, Any]) -> str:
    """Try to extract owner/repo from finding fields."""
    for key in ("repo", "repository", "repo_full_name", "full_name"):
        v = finding.get(key)
        if v and isinstance(v, str) and "/" in v:
            return v.strip()
    return ""


def _try_read_candidate(
    path: str, finding: dict[str, Any], source_reader: Any
) -> Any | None:
    """Attempt to read a candidate path via the source reader."""
    try:
        augmented = {**finding, "file_path": path}
        return source_reader.read(augmented)
    except Exception:
        return None


def _get_event_loop() -> asyncio.AbstractEventLoop:
    """Return the running event loop or create a new one."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # Already in async context — callers should use await directly.
            import concurrent.futures

            future: concurrent.futures.Future[Any] = concurrent.futures.Future()
            raise RuntimeError(
                "source_locator called from async context; use locate_source_async instead"
            )
        return loop
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop
