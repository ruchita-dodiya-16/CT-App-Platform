from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

from services.sca.models import PackageFinding, VerifyDependenciesResult

_SLACK_DEDUPE_TTL_SECONDS = int(os.getenv("SCA_SLACK_DEDUPE_TTL_SECONDS", "604800"))
_SLACK_REASON_CODES = {"malicious_package", "possible_typosquat"}


@dataclass(frozen=True)
class SlackAlertItem:
    title: str
    severity: Literal["critical"]
    rule: Literal["sca.verify_dependencies"]
    repo: str
    pr_number: int
    pr_url: str
    verdict: Literal["block"]
    body: str
    fields: dict[str, str]
    dedupe_key: str


def _coordinate(package: PackageFinding) -> str:
    version = package.resolved_version or package.requested_specifier or ""
    return f"{package.name}@{version}" if version else package.name


def _is_lockfile(path: str | None) -> bool:
    return PurePosixPath((path or "").replace("\\", "/")).name in {"package-lock.json", "poetry.lock", "Pipfile.lock"}


def _inline_fix_text(*, result: VerifyDependenciesResult, package: PackageFinding) -> str:
    for safer in result.safer_versions:
        if safer.ecosystem == package.ecosystem and safer.name == package.name:
            return f"Recommended fix: upgrade to {safer.recommended_specifier}."
    for alternative in result.safer_alternatives:
        if alternative.ecosystem == package.ecosystem and alternative.name == package.name:
            suffix = f" {alternative.recommended_specifier}" if alternative.recommended_specifier else ""
            return f"Recommended fix: replace with {alternative.alternative}{suffix}."
    return ""


def build_sca_inline_comments(
    *,
    result: VerifyDependenciesResult,
    changed_files: list[str],
    commentable_lines: dict[str, set[int]],
) -> list[dict]:
    changed = set(changed_files)
    comments: list[dict] = []
    seen: set[tuple[str, str, str | None, str]] = set()
    for package in result.blocked_packages + result.risky_packages:
        if not package.source_file or package.source_file not in changed or _is_lockfile(package.source_file):
            continue
        allowed = commentable_lines.get(package.source_file)
        if not allowed:
            continue
        reason_code = package.reason_codes[0]
        key = (package.ecosystem, package.name, package.resolved_version, reason_code)
        if key in seen:
            continue
        seen.add(key)
        line = min(allowed)
        action = "Blocked" if package in result.blocked_packages else "Warning"
        fix = _inline_fix_text(result=result, package=package)
        body_lines = [f"CognitivTrust SCA: {action} {_coordinate(package)}.", package.reason]
        if fix:
            body_lines.append(fix)
        comments.append(
            {
                "path": package.source_file,
                "line": line,
                "body": "\n".join(body_lines),
                "severity": package.severity,
                "dedupe_key": ":".join([package.ecosystem, package.name, package.resolved_version or "", reason_code]),
            }
        )
    return comments


def build_sca_summary_comment(*, result: VerifyDependenciesResult, lockfile_only: bool) -> str | None:
    if result.verdict == "allow" and os.getenv("SCA_DEBUG_SUMMARY_ON_ALLOW", "false").lower() != "true":
        return None
    lines = [
        "## CognitivTrust Dependency Check",
        "",
        f"Verdict: {result.verdict.upper()}",
        "",
    ]
    if lockfile_only:
        lines.extend(["Dependency changes were detected only in lockfiles.", ""])
    if result.blocked_packages:
        lines.append("Blocked:")
        for package in result.blocked_packages:
            lines.append(f"- {package.ecosystem} {_coordinate(package)} - {package.reason}")
        lines.append("")
    if result.risky_packages:
        lines.append("Warnings:")
        for package in result.risky_packages:
            lines.append(f"- {package.ecosystem} {_coordinate(package)} - {package.reason}")
        lines.append("")
    if result.safer_versions or result.safer_alternatives:
        lines.append("Recommended changes:")
        for safer in result.safer_versions:
            lines.append(f"- Replace {safer.name} with {safer.recommended_specifier}.")
        for alternative in result.safer_alternatives:
            suffix = f" {alternative.recommended_specifier}" if alternative.recommended_specifier else ""
            lines.append(f"- Replace {alternative.name} with {alternative.alternative}{suffix}.")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def slack_dedupe_key(
    *,
    repo_full_name: str,
    pr_number: int,
    head_sha: str,
    ecosystem: str,
    name: str,
    reason_code: str,
) -> str:
    return f"{repo_full_name}:{pr_number}:{head_sha}:{ecosystem}:{name}:{reason_code}"


def _has_critical_advisory(package: PackageFinding) -> bool:
    return any(advisory.severity == "critical" for advisory in package.advisories)


def should_send_sca_slack_alert(
    *,
    result: VerifyDependenciesResult,
    redis_client: "redis.Redis",
    repo_full_name: str,
    pr_number: int,
    head_sha: str,
) -> list[SlackAlertItem]:
    if result.verdict != "block":
        return []
    alerts: list[SlackAlertItem] = []
    pr_url = f"https://github.com/{repo_full_name}/pull/{pr_number}"
    for package in result.blocked_packages:
        for reason_code in package.reason_codes:
            eligible = (
                package.severity == "critical"
                or reason_code in _SLACK_REASON_CODES
                or (reason_code == "known_vulnerability" and _has_critical_advisory(package))
            )
            if not eligible:
                continue
            dedupe_key = slack_dedupe_key(
                repo_full_name=repo_full_name,
                pr_number=pr_number,
                head_sha=head_sha,
                ecosystem=package.ecosystem,
                name=package.name,
                reason_code=reason_code,
            )
            marker_key = f"sca:slack_dedupe:{dedupe_key}"
            if not redis_client.set(marker_key, "", nx=True, ex=_SLACK_DEDUPE_TTL_SECONDS):
                continue
            fix = ""
            for safer in result.safer_versions:
                if safer.ecosystem == package.ecosystem and safer.name == package.name:
                    fix = safer.recommended_specifier
                    break
            for alternative in result.safer_alternatives:
                if alternative.ecosystem == package.ecosystem and alternative.name == package.name:
                    fix = alternative.alternative
                    break
            alerts.append(
                SlackAlertItem(
                    title="Critical dependency risk blocked",
                    severity="critical",
                    rule="sca.verify_dependencies",
                    repo=repo_full_name,
                    pr_number=pr_number,
                    pr_url=pr_url,
                    verdict="block",
                    body=f"CognitivTrust blocked {package.name}: {package.reason}",
                    fields={
                        "Package": f"{package.ecosystem}:{package.name}",
                        "Reason": reason_code,
                        "Fix": fix,
                    },
                    dedupe_key=dedupe_key,
                )
            )
    return alerts
