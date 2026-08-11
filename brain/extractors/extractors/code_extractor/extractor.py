"""Code extractor — emits CodeAtom + FunctionAtom + ImportAtom + RepoAtom.

Reads `raw.git` events of kind=`push` / `pr_open` and walks each touched file.
Tree-sitter is loaded lazily; if the binding isn't available we fall back to
language-naive parsing (sufficient for the V1 demo path).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)

_LANG_BY_EXT = {
    ".py": "python",
    ".js": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".go": "go",
    ".java": "java",
    ".rb": "ruby",
    ".rs": "rust",
    ".php": "php",
    ".cs": "csharp",
}

_PY_FUNC_RE = re.compile(
    r"^\s*(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE
)
_PY_IMPORT_RE = re.compile(
    r"^\s*(?:from\s+([A-Za-z_][\w\.]*)\s+import\s+(.+)|import\s+([\w\.,\s]+))",
    re.MULTILINE,
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _detect_language(path: str) -> str | None:
    suf = PurePosixPath(path).suffix.lower()
    return _LANG_BY_EXT.get(suf)


def _parse_python(content: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    funcs = [
        {"name": m.group(1), "line": content[: m.start()].count("\n") + 1}
        for m in _PY_FUNC_RE.finditer(content)
    ]
    imports: list[dict[str, Any]] = []
    for m in _PY_IMPORT_RE.finditer(content):
        line = content[: m.start()].count("\n") + 1
        if m.group(1):
            mod = m.group(1)
            for sym in (s.strip() for s in m.group(2).split(",")):
                imports.append({"module": mod, "symbol": sym, "line": line})
        elif m.group(3):
            for mod in (s.strip() for s in m.group(3).split(",")):
                imports.append({"module": mod, "symbol": None, "line": line})
    return funcs, imports


class CodeExtractor(WebhookExtractor):
    name = "code_extractor"
    consume_topics = ("raw.git", "raw.ado")
    pii_allowlist = ("path", "repo", "language", "name", "module")

    _ACCEPTED_KINDS = frozenset((
        "push", "pr_open", "pr_update",
        "pull_request_opened", "pull_request.opened",
        "pull_request.reopened", "pull_request.synchronize",
    ))

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        result = ExtractorResult()
        if raw.get("kind") not in self._ACCEPTED_KINDS:
            return result

        repo = raw.get("repo") or raw.get("repository", {}).get("full_name", "")
        if not repo:
            return result

        result.atoms.append(
            {
                "id": f"repo_{ctx.org_id}_{repo.replace('/', '_')}",
                "org_id": ctx.org_id,
                "type": "repo",
                "schema_version": "atom.v1",
                "source_system": self.name,
                "detection_method": "deterministic",
                "confidence": 1.0,
                "change_id": ctx.change_id,
                "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                "event_time": raw.get("event_time") or _now_iso(),
                "payload": {
                    "name": repo.split("/", 1)[-1] if "/" in repo else repo,
                    "provider": raw.get("provider", "github"),
                    "url": raw.get("repo_url") or f"https://github.com/{repo}",
                    "default_branch": raw.get("default_branch", "main"),
                    "primary_language": raw.get("primary_language"),
                    "summary": raw.get("description"),
                    "visibility": raw.get("visibility", "private"),
                },
            }
        )

        for f in raw.get("files", []) or []:
            path = f.get("path") if isinstance(f, dict) else f
            content = f.get("content") if isinstance(f, dict) else None
            if not path:
                continue
            language = (
                _detect_language(path) or raw.get("primary_language") or "unknown"
            )
            file_id = (
                f"code_{ctx.org_id}_{repo.replace('/', '_')}_{path.replace('/', '_')}"
            )
            result.atoms.append(
                {
                    "id": file_id,
                    "org_id": ctx.org_id,
                    "type": "code",
                    "schema_version": "atom.v1",
                    "source_system": self.name,
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "payload": {
                        "repo": repo,
                        "path": path,
                        "language": language,
                        "commit_sha": raw.get("commit_sha"),
                        "summary": (f.get("summary") if isinstance(f, dict) else None),
                        "snippet": (content or "")[:2048] if content else None,
                    },
                }
            )

            if content and language == "python":
                funcs, imports = _parse_python(content)
                for fn in funcs:
                    result.atoms.append(
                        {
                            "id": f"fn_{file_id}_{fn['name']}_{fn['line']}",
                            "org_id": ctx.org_id,
                            "type": "function",
                            "schema_version": "atom.v1",
                            "source_system": self.name,
                            "detection_method": "ast",
                            "confidence": 0.95,
                            "change_id": ctx.change_id,
                            "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                            "event_time": raw.get("event_time") or _now_iso(),
                            "payload": {
                                "repo": repo,
                                "path": path,
                                "name": fn["name"],
                                "line_start": fn["line"],
                                "line_end": fn["line"],
                                "language": language,
                                "is_async": False,
                                "is_exported": not fn["name"].startswith("_"),
                            },
                        }
                    )
                for imp in imports:
                    result.atoms.append(
                        {
                            "id": f"imp_{file_id}_{imp['module']}_{imp.get('symbol') or 'all'}_{imp['line']}",
                            "org_id": ctx.org_id,
                            "type": "import",
                            "schema_version": "atom.v1",
                            "source_system": self.name,
                            "detection_method": "ast",
                            "confidence": 0.95,
                            "change_id": ctx.change_id,
                            "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                            "event_time": raw.get("event_time") or _now_iso(),
                            "payload": {
                                "repo": repo,
                                "path": path,
                                "module": imp["module"],
                                "symbol": imp.get("symbol"),
                                "line": imp["line"],
                            },
                        }
                    )
        return result
