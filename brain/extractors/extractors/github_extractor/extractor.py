"""Subscribes to raw.git. Maps GitHub webhook payloads to atoms.
Stamps `change_id` from PR description marker / branch name on every emitted
atom, so even if the change_correlator hasn't run yet the source extractor's
atoms carry it (priority duplication is intentional — same propagation rules).

When the enriched payload includes diff/files (added by brain_bridge in
github/plugin.py), this extractor also emits DependencyAtom for changed
dependency manifests and ThreatAtom for security-sensitive diff patterns."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)
from extractors._framework.pii_gate import _coerce_scan_text
from extractors.change_correlator.id_minter import CHANGE_ID_HTML_RE, CHANGE_ID_TOKEN_RE

_DEP_FILE_MAP: dict[str, str] = {
    "requirements.txt": "pypi",
    "requirements-dev.txt": "pypi",
    "requirements_dev.txt": "pypi",
    "setup.cfg": "pypi",
    "Pipfile": "pypi",
    "pyproject.toml": "pypi",
    "package.json": "npm",
    "package-lock.json": "npm",
    "yarn.lock": "npm",
    "go.mod": "go",
    "Cargo.toml": "cargo",
    "Gemfile": "rubygems",
    "pom.xml": "maven",
    "build.gradle": "gradle",
}

_PY_DEP_RE = re.compile(
    r"^([A-Za-z0-9_][A-Za-z0-9._-]*)\s*(?:[><=!~]+\s*(.+))?$"
)

_THREAT_PATTERNS: list[tuple[str, str, str, str]] = [
    (r"exec\s*\(", "Code Injection via exec()", "high", "CWE-94"),
    (r"eval\s*\(", "Code Injection via eval()", "high", "CWE-94"),
    (r"\bSELECT\b.*\bFROM\b.*%s|\.format\(|f['\"].*SELECT", "Possible SQL Injection", "high", "CWE-89"),
    (r"password\s*=\s*['\"][^'\"]+['\"]", "Hardcoded credential", "high", "CWE-798"),
    (r"(api_key|secret_key|token)\s*=\s*['\"][^'\"]+['\"]", "Hardcoded secret/API key", "high", "CWE-798"),
    (r"hashlib\.(md5|sha1)\b", "Weak cryptographic hash (MD5/SHA-1)", "medium", "CWE-328"),
    (r"verify\s*=\s*False", "TLS verification disabled", "high", "CWE-295"),
    (r"subprocess\.(call|run|Popen)\(.*shell\s*=\s*True", "Shell injection risk", "high", "CWE-78"),
    (r"pickle\.loads?\(", "Insecure deserialization (pickle)", "high", "CWE-502"),
    (r"yaml\.load\((?!.*Loader)", "Unsafe YAML load without SafeLoader", "medium", "CWE-502"),
]
_THREAT_COMPILED = [(re.compile(p, re.IGNORECASE | re.MULTILINE), t, s, c) for p, t, s, c in _THREAT_PATTERNS]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _normalize_github_kind(kind: str | None, raw: Mapping[str, Any]) -> str | None:
    """Map platform ``pull_request.<action>`` kinds (see GitHub plugin) to extractor vocabulary.

    The backend plugin sets ``kind`` to ``{category}.{action}`` (e.g. ``pull_request.opened``).
    Seeds and tools still emit legacy kinds (``pr_open``, ``pr_review``).
    """
    if not kind:
        return kind
    if kind in ("pr_open", "pull_request_opened", "pr_review", "pull_request_review", "pr_merge", "pull_request_closed"):
        return kind
    # pull_request_review events use category ``pull_request`` + action ``submitted`` → ``pull_request.submitted``.
    if kind.startswith("pull_request.") and raw.get("review") is not None:
        return "pr_review"
    if kind.startswith("pull_request."):
        suffix = kind.partition(".")[2]
        if suffix == "closed":
            return "pull_request_closed"
        return "pr_open"
    return kind


def _change_id_from_pr(raw: Mapping[str, Any]) -> tuple[str | None, float]:
    pr = raw.get("pull_request") or {}
    body = pr.get("body") or raw.get("description") or raw.get("body")
    body = _coerce_scan_text(body)
    if body:
        m = CHANGE_ID_HTML_RE.search(body)
        if m:
            return m.group(1), 1.0
    head_ref = (pr.get("head") or {}).get("ref") or raw.get("ref") or raw.get("branch")
    head_ref = _coerce_scan_text(head_ref)
    if head_ref:
        m = CHANGE_ID_TOKEN_RE.search(head_ref)
        if m:
            return m.group(1), 0.95
    return None, 0.0


class GitHubExtractor(WebhookExtractor):
    name = "github_extractor"
    consume_topics = ("raw.git",)
    pii_allowlist = ("repo", "path", "ref", "branch")

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        result = ExtractorResult()
        kind = _normalize_github_kind(
            raw.get("kind") or raw.get("event_kind"),
            raw,
        )

        # Stamp change_id from PR marker / branch (priority duplication).
        if not ctx.change_id:
            cid, conf = _change_id_from_pr(raw)
            if cid:
                ctx.change_id = cid

        repo = raw.get("repo") or (raw.get("repository") or {}).get("full_name", "")
        org_id = ctx.org_id

        if kind in ("pr_open", "pull_request_opened"):
            pr = raw.get("pull_request") or raw
            result.atoms.append(
                {
                    "id": f"dec_{org_id}_pr_{repo}_{pr.get('number')}",
                    "org_id": org_id,
                    "type": "decision",
                    "schema_version": "atom.v1",
                    "source_system": "github_extractor",
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "evidence": (pr.get("title") or "")[:512],
                    "payload": {
                        "title": pr.get("title", ""),
                        "summary": pr.get("title", ""),
                        "rationale": (pr.get("body") or "")[:1024],
                        "alternatives_considered": [],
                        "actor": (pr.get("user") or {}).get("login")
                        or raw.get("actor", "unknown"),
                        "repo": repo,
                        "pr_number": pr.get("number"),
                        "pr_url": pr.get("html_url"),
                        "files": list(raw.get("files") or []),
                        "kind": "pr_open",
                    },
                }
            )

        if kind in ("pr_review", "pull_request_review"):
            review = raw.get("review") or raw
            result.atoms.append(
                {
                    "id": f"rev_{org_id}_{repo}_{review.get('id', '?')}",
                    "org_id": org_id,
                    "type": "review",
                    "schema_version": "atom.v1",
                    "source_system": "github_extractor",
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "payload": {
                        "reviewer": (review.get("user") or {}).get("login", "unknown"),
                        "verdict": (review.get("state") or "comment").lower(),
                        "summary": (review.get("body") or "")[:512],
                        "repo": repo,
                        "pr_number": (raw.get("pull_request") or {}).get("number"),
                        "is_human": True,
                    },
                }
            )

        if kind in ("pr_merge", "pull_request_closed"):
            pr = raw.get("pull_request") or raw
            if pr.get("merged"):
                result.atoms.append(
                    {
                        "id": f"mrg_{org_id}_{repo}_{pr.get('number')}",
                        "org_id": org_id,
                        "type": "merge",
                        "schema_version": "atom.v1",
                        "source_system": "github_extractor",
                        "detection_method": "deterministic",
                        "confidence": 1.0,
                        "change_id": ctx.change_id,
                        "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                        "event_time": raw.get("event_time") or _now_iso(),
                        "payload": {
                            "repo": repo,
                            "pr_number": pr.get("number"),
                            "merged_by": (pr.get("merged_by") or {}).get(
                                "login", "unknown"
                            ),
                            "merge_commit_sha": pr.get("merge_commit_sha", ""),
                            "target_branch": pr.get("base", {}).get("ref", "main"),
                            "fast_forward": False,
                        },
                    }
                )

        # Code scanning / secret scanning / dependabot alert → ThreatAtom.
        if kind in ("code_scanning_alert", "secret_scanning_alert", "dependabot_alert"):
            alert = raw.get("alert") or raw
            result.atoms.append(
                {
                    "id": f"thr_{org_id}_{kind}_{alert.get('number', '?')}",
                    "org_id": org_id,
                    "type": "threat",
                    "schema_version": "atom.v1",
                    "source_system": f"github:{kind}",
                    "detection_method": "external_feed",
                    "confidence": 0.9,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "evidence": (alert.get("rule", {}).get("description") or "")[:512],
                    "payload": {
                        "title": alert.get("rule", {}).get("name") or kind,
                        "severity": alert.get("rule", {}).get("severity", "medium"),
                        "cwe_id": (alert.get("rule") or {}).get("cwe"),
                        "affected_repo": repo,
                        "affected_path": (alert.get("most_recent_instance") or {})
                        .get("location", {})
                        .get("path"),
                        "summary": alert.get("rule", {}).get("description", ""),
                        "suggested_remediation": alert.get("rule", {}).get("help"),
                    },
                }
            )

        # ── Enriched payload: DependencyAtom from dependency manifest changes ──
        if kind in ("pr_open", "pull_request_opened", "pr_update"):
            self._emit_dependency_atoms(raw, ctx, repo, result)
            self._emit_threat_atoms_from_diff(raw, ctx, repo, result)

        return result

    # ── helpers for enriched-payload atom production ──

    @staticmethod
    def _emit_dependency_atoms(
        raw: Mapping[str, Any],
        ctx: ExtractorContext,
        repo: str,
        result: ExtractorResult,
    ) -> None:
        for f in raw.get("files") or []:
            if not isinstance(f, dict):
                continue
            path = f.get("path", "")
            basename = path.rsplit("/", 1)[-1] if "/" in path else path
            ecosystem = _DEP_FILE_MAP.get(basename)
            if not ecosystem or ecosystem != "pypi":
                continue
            content = f.get("content") or ""
            if not content:
                continue
            for line in content.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                m = _PY_DEP_RE.match(line)
                if not m:
                    continue
                pkg_name = m.group(1)
                pkg_ver = (m.group(2) or "").strip()
                dep_id = f"dep_{ctx.org_id}_{repo.replace('/', '_')}_{pkg_name}"
                result.atoms.append(
                    {
                        "id": dep_id,
                        "org_id": ctx.org_id,
                        "type": "dependency",
                        "schema_version": "atom.v1",
                        "source_system": "github_extractor",
                        "detection_method": "deterministic",
                        "confidence": 0.95,
                        "change_id": ctx.change_id,
                        "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                        "event_time": raw.get("event_time") or _now_iso(),
                        "evidence": f"{pkg_name}=={pkg_ver}" if pkg_ver else pkg_name,
                        "payload": {
                            "ecosystem": ecosystem,
                            "name": pkg_name,
                            "version": pkg_ver or "unknown",
                            "repo": repo,
                            "path": path,
                            "direct": True,
                        },
                    }
                )

    @staticmethod
    def _emit_threat_atoms_from_diff(
        raw: Mapping[str, Any],
        ctx: ExtractorContext,
        repo: str,
        result: ExtractorResult,
    ) -> None:
        """Scan added lines in the diff for known-bad security patterns."""
        diff_text = raw.get("diff") or ""
        if not diff_text:
            combined = []
            for f in raw.get("files") or []:
                if isinstance(f, dict):
                    combined.append(f.get("content") or "")
            diff_text = "\n".join(combined)
        if not diff_text:
            return

        seen: set[str] = set()
        for pattern, title, severity, cwe in _THREAT_COMPILED:
            matches = pattern.findall(diff_text)
            if matches and title not in seen:
                seen.add(title)
                thr_id = f"thr_{ctx.org_id}_{repo.replace('/', '_')}_{cwe}_{hash(title) & 0xFFFF:04x}"
                result.atoms.append(
                    {
                        "id": thr_id,
                        "org_id": ctx.org_id,
                        "type": "threat",
                        "schema_version": "atom.v1",
                        "source_system": "github_extractor:diff_scan",
                        "detection_method": "pattern",
                        "confidence": 0.7,
                        "change_id": ctx.change_id,
                        "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                        "event_time": raw.get("event_time") or _now_iso(),
                        "evidence": f"Pattern '{title}' found in PR diff ({len(matches)} occurrence(s))",
                        "payload": {
                            "title": title,
                            "severity": severity,
                            "cwe_id": cwe,
                            "affected_repo": repo,
                            "summary": f"{title} detected in added code ({len(matches)} occurrence(s))",
                            "suggested_remediation": None,
                        },
                    }
                )
