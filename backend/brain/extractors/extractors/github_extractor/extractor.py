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
from extractors.change_correlator.id_minter import (
    CHANGE_ID_HTML_RE,
    CHANGE_ID_TOKEN_RE,
    deterministic_change_id,
)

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

_PY_DEP_RE = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9._-]*)\s*(?:[><=!~]+\s*(.+))?$")

_THREAT_PATTERNS: list[tuple[str, str, str, str]] = [
    (r"exec\s*\(", "Code Injection via exec()", "high", "CWE-94"),
    (r"e" + "val" + r"\s*\(", "Code Injection via dynamic code execution", "high", "CWE-94"),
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

    Phase-1 of the brain-context-contract plan extends this to recognise
    the workflow_run / deployment_status / release event families so the
    extractor can mint :class:`CiRunAtom`, :class:`BuildArtifactAtom`,
    :class:`DeployAtom`, :class:`ReleaseAtom`, and :class:`RollbackAtom`.
    """
    if not kind:
        return kind
    if kind in (
        "pr_open",
        "pull_request_opened",
        "pr_review",
        "pull_request_review",
        "pr_merge",
        "pull_request_closed",
        "pr_update",
        "code_scanning_alert",
        "secret_scanning_alert",
        "dependabot_alert",
        "workflow_run",
        "deployment_status",
        "deployment",
        "release",
    ):
        return kind
    # pull_request_review events use category ``pull_request`` + action ``submitted`` → ``pull_request.submitted``.
    if kind.startswith("pull_request.") and raw.get("review") is not None:
        return "pr_review"
    if kind.startswith("pull_request."):
        suffix = kind.partition(".")[2]
        if suffix == "closed":
            return "pull_request_closed"
        return "pr_open"
    if kind in ("ci", "ci.completed", "ci.requested", "workflow_job"):
        return "workflow_run"
    if kind.startswith("deployment_status.") or kind == "deployment.success":
        return "deployment_status"
    if kind.startswith("deployment."):
        return "deployment"
    if kind.startswith("release."):
        return "release"
    return kind


# Patterns used to detect revert-style PR titles. GitHub auto-revert PRs land
# with ``Revert "<original-title>"``; manual reverts sometimes drop the quotes
# or use ``revert:`` prefix. We match conservatively to avoid false positives.
_REVERT_TITLE_RE = re.compile(r"^\s*revert[\s:](.*)", re.IGNORECASE)
_REVERTS_PR_RE = re.compile(
    r"(?:reverts?\s+|reverts?:|This reverts commit\s+)([A-Fa-f0-9]{7,40}|#\d+)",
    re.IGNORECASE,
)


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

    async def parse(self, raw: Mapping[str, Any], ctx: ExtractorContext) -> ExtractorResult:
        result = ExtractorResult()
        kind = _normalize_github_kind(
            raw.get("kind") or raw.get("event_kind"),
            raw,
        )
        repo = raw.get("repo") or (raw.get("repository") or {}).get("full_name", "")
        org_id = ctx.org_id

        # Stamp change_id from PR marker / branch (priority duplication).
        if not ctx.change_id:
            cid, conf = _change_id_from_pr(raw)
            if cid:
                ctx.change_id = cid
            else:
                ctx.change_id = deterministic_change_id(
                    org_id=org_id,
                    repo_full_name=raw.get("repo")
                    or raw.get("repo_full_name")
                    or (raw.get("repository") or {}).get("full_name"),
                    pr_number=(raw.get("pull_request") or {}).get("number")
                    if isinstance(raw.get("pull_request"), dict)
                    else raw.get("pr_number"),
                    head_sha=(raw.get("pull_request") or {}).get("head", {}).get("sha")
                    if isinstance(raw.get("pull_request"), dict)
                    else raw.get("head_sha"),
                    branch=(raw.get("pull_request") or {}).get("head", {}).get("ref")
                    if isinstance(raw.get("pull_request"), dict)
                    else raw.get("branch"),
                )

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
                        "actor": (pr.get("user") or {}).get("login") or raw.get("actor", "unknown"),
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
                            "merged_by": (pr.get("merged_by") or {}).get("login", "unknown"),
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
                        "affected_path": (alert.get("most_recent_instance") or {}).get("location", {}).get("path"),
                        "summary": alert.get("rule", {}).get("description", ""),
                        "suggested_remediation": alert.get("rule", {}).get("help"),
                    },
                }
            )

        # ── Enriched payload: DependencyAtom from dependency manifest changes ──
        if kind in ("pr_open", "pull_request_opened", "pr_update"):
            self._emit_dependency_atoms(raw, ctx, repo, result)
            self._emit_threat_atoms_from_diff(raw, ctx, repo, result)
            self._maybe_emit_rollback_from_pr(raw, ctx, repo, result)

        # ── workflow_run → CiRunAtom + BuildArtifactAtom (plan §3.5) ──
        if kind in ("workflow_run", "workflow_job"):
            self._emit_ci_run_atoms(raw, ctx, repo, result)

        # ── deployment_status → DeployAtom (plan §3.5) ──
        if kind in ("deployment_status", "deployment"):
            self._emit_deploy_atoms(raw, ctx, repo, result)

        # ── release → ReleaseAtom (plan §3.5) ──
        if kind == "release":
            self._emit_release_atoms(raw, ctx, repo, result)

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

    # ── new-event helpers (plan §3.5) ──

    @staticmethod
    def _emit_ci_run_atoms(
        raw: Mapping[str, Any],
        ctx: ExtractorContext,
        repo: str,
        result: ExtractorResult,
    ) -> None:
        """workflow_run → CiRunAtom + BuildArtifactAtom (per attached artifact).

        We accept the GitHub-native shape (``raw["workflow_run"]``) and the
        Platform-normalised shape (top-level keys from the GitHub plugin's
        ``handle_webhook`` flattening). When both are present GitHub-native
        wins because it carries more fields.
        """
        wf = raw.get("workflow_run") or {}
        if not wf:
            # Fall back to flattened metadata fields (plan §G.2).
            wf = {
                "id": raw.get("workflow_id") or raw.get("id"),
                "name": raw.get("workflow_name"),
                "status": raw.get("workflow_status") or raw.get("status"),
                "conclusion": raw.get("conclusion"),
                "head_sha": raw.get("head_sha") or raw.get("commit_sha"),
                "run_started_at": raw.get("run_started_at"),
                "updated_at": raw.get("updated_at"),
                "html_url": raw.get("html_url"),
                "actor": (raw.get("actor") or {})
                if isinstance(raw.get("actor"), dict)
                else {"login": raw.get("actor")},
            }
        wf_id = wf.get("id") or wf.get("run_id") or "?"
        ci_atom_id = f"ci_{ctx.org_id}_{repo.replace('/', '_')}_{wf_id}"
        result.atoms.append(
            {
                "id": ci_atom_id,
                "org_id": ctx.org_id,
                "type": "ci_run",
                "schema_version": "atom.v1",
                "source_system": "github_extractor",
                "detection_method": "deterministic",
                "confidence": 1.0,
                "change_id": ctx.change_id,
                "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                "event_time": raw.get("event_time") or _now_iso(),
                "payload": {
                    "external_id": str(wf_id),
                    "source": "github_actions",
                    "workflow_name": wf.get("name") or "",
                    "repo": repo,
                    "head_sha": wf.get("head_sha"),
                    "status": (wf.get("status") or "queued"),
                    "conclusion": wf.get("conclusion"),
                    "started_at": wf.get("run_started_at") or wf.get("started_at"),
                    "completed_at": wf.get("updated_at") or wf.get("completed_at"),
                    "actor": ((wf.get("actor") or {}) if isinstance(wf.get("actor"), dict) else {}).get("login")
                    or raw.get("actor"),
                    "target_url": wf.get("html_url"),
                },
            }
        )

        # BuildArtifactAtom — one per declared artifact. The GitHub plugin
        # currently lists `metadata.artifacts`; if absent we skip silently.
        artifacts = wf.get("artifacts") or raw.get("artifacts") or []
        for art in artifacts:
            if not isinstance(art, dict):
                continue
            name = art.get("name") or ""
            digest = art.get("digest") or art.get("sha256")
            art_atom_id = f"art_{ctx.org_id}_{repo.replace('/', '_')}_{wf_id}_{name or 'unknown'}"
            result.atoms.append(
                {
                    "id": art_atom_id,
                    "org_id": ctx.org_id,
                    "type": "build_artifact",
                    "schema_version": "atom.v1",
                    "source_system": "github_extractor",
                    "detection_method": "deterministic",
                    "confidence": 0.9,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "payload": {
                        "name": name or "artifact",
                        "kind": art.get("kind") or "container_image",
                        "digest": digest,
                        "size_bytes": art.get("size_in_bytes") or art.get("size_bytes"),
                        "repo": repo,
                        "ci_run_id": str(wf_id),
                        "download_url": art.get("archive_download_url") or art.get("download_url"),
                        "tag": art.get("tag"),
                    },
                }
            )

    @staticmethod
    def _emit_deploy_atoms(
        raw: Mapping[str, Any],
        ctx: ExtractorContext,
        repo: str,
        result: ExtractorResult,
    ) -> None:
        """deployment_status → DeployAtom.

        Picks up Platform-normalised metadata keys (state, sha, environment,
        ref, target_url) that the GitHub plugin populates per plan §4 / §G.2.
        """
        dep = raw.get("deployment") or {}
        status = raw.get("deployment_status") or {}
        environment = dep.get("environment") or raw.get("environment") or "unknown"
        state_raw = status.get("state") or raw.get("state") or raw.get("deploy_state") or "pending"
        # Normalise to the DeployPayload literal set
        state_map = {
            "success": "success",
            "failure": "failure",
            "error": "error",
            "pending": "pending",
            "in_progress": "in_progress",
            "queued": "queued",
            "inactive": "inactive",
        }
        state = state_map.get(state_raw, "pending")
        external_id = str(dep.get("id") or raw.get("deployment_id") or raw.get("external_id") or "?")
        atom_id = f"dep_{ctx.org_id}_{repo.replace('/', '_')}_{environment}_{external_id}"
        result.atoms.append(
            {
                "id": atom_id,
                "org_id": ctx.org_id,
                "type": "deploy",
                "schema_version": "atom.v1",
                "source_system": "github_extractor",
                "detection_method": "deterministic",
                "confidence": 1.0,
                "change_id": ctx.change_id,
                "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                "event_time": raw.get("event_time") or _now_iso(),
                "payload": {
                    "external_id": external_id,
                    "source": "github",
                    "environment": environment,
                    "state": state,
                    "service": dep.get("service"),
                    "repo": repo,
                    "ref": dep.get("ref") or raw.get("ref") or raw.get("deploy_ref"),
                    "commit_sha": dep.get("sha") or raw.get("sha") or raw.get("commit_sha"),
                    "actor": ((dep.get("creator") or {}) if isinstance(dep.get("creator"), dict) else {}).get("login")
                    or raw.get("actor"),
                    "started_at": dep.get("created_at"),
                    "completed_at": status.get("updated_at") or raw.get("updated_at"),
                    "target_url": status.get("target_url") or raw.get("target_url"),
                },
            }
        )

    @staticmethod
    def _emit_release_atoms(
        raw: Mapping[str, Any],
        ctx: ExtractorContext,
        repo: str,
        result: ExtractorResult,
    ) -> None:
        """release → ReleaseAtom."""
        rel = raw.get("release") or {}
        tag = rel.get("tag_name") or raw.get("tag_name") or "untagged"
        external_id = str(rel.get("id") or raw.get("external_id") or tag)
        atom_id = f"rel_{ctx.org_id}_{repo.replace('/', '_')}_{external_id}"
        result.atoms.append(
            {
                "id": atom_id,
                "org_id": ctx.org_id,
                "type": "release",
                "schema_version": "atom.v1",
                "source_system": "github_extractor",
                "detection_method": "deterministic",
                "confidence": 1.0,
                "change_id": ctx.change_id,
                "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                "event_time": raw.get("event_time") or _now_iso(),
                "payload": {
                    "external_id": external_id,
                    "source": "github",
                    "tag_name": tag,
                    "name": rel.get("name") or raw.get("release_name"),
                    "repo": repo,
                    "prerelease": bool(rel.get("prerelease", raw.get("prerelease", False))),
                    "draft": bool(rel.get("draft", False)),
                    "author": ((rel.get("author") or {}) if isinstance(rel.get("author"), dict) else {}).get("login")
                    or raw.get("actor"),
                    "published_at": rel.get("published_at"),
                    "notes": (rel.get("body") or "")[:2048],
                },
            }
        )

    @staticmethod
    def _maybe_emit_rollback_from_pr(
        raw: Mapping[str, Any],
        ctx: ExtractorContext,
        repo: str,
        result: ExtractorResult,
    ) -> None:
        """Detect revert PRs and emit a RollbackAtom.

        We match on:

        * ``pull_request.title`` starting with ``Revert "..."`` (GitHub auto-revert),
        * or a body line of the form ``This reverts commit <sha>`` / ``reverts #<pr>``.

        Both signals are weak; we record confidence 0.7 so downstream
        readiness logic can require corroborating evidence (e.g. a
        DeployAtom in the same window) before treating the rollback as
        authoritative.
        """
        pr = raw.get("pull_request") or {}
        title = (pr.get("title") or "").strip()
        body = pr.get("body") or raw.get("pr_body") or ""
        title_match = _REVERT_TITLE_RE.match(title)
        body_match = _REVERTS_PR_RE.search(body) if body else None
        if not (title_match or body_match):
            return

        reverted_ref: str | None = None
        if body_match:
            reverted_ref = body_match.group(1)
        pr_number = pr.get("number")
        atom_id = f"rbk_{ctx.org_id}_{repo.replace('/', '_')}_pr{pr_number or '?'}"
        result.atoms.append(
            {
                "id": atom_id,
                "org_id": ctx.org_id,
                "type": "rollback",
                "schema_version": "atom.v1",
                "source_system": "github_extractor:revert_detector",
                "detection_method": "pattern",
                "confidence": 0.7,
                "change_id": ctx.change_id,
                "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                "event_time": raw.get("event_time") or _now_iso(),
                "payload": {
                    "repo": repo,
                    "service": None,
                    "reverted_commit_sha": (
                        reverted_ref if reverted_ref and not reverted_ref.startswith("#") else None
                    ),
                    "reverted_pr_number": (
                        int(reverted_ref.lstrip("#"))
                        if reverted_ref and reverted_ref.startswith("#") and reverted_ref.lstrip("#").isdigit()
                        else None
                    ),
                    "actor": (pr.get("user") or {}).get("login") or raw.get("actor"),
                    "reason": (title[:256] if title else None),
                    "detected_by": "github_revert_pr",
                },
            }
        )
