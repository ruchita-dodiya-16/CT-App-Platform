# SCA v2.5 - Spec §9 Read-only copilot tools
from __future__ import annotations

from typing import Any

from services.sca.models import PackageFinding, VerifyDependenciesResult

_SESSION_RESULTS: dict[int, VerifyDependenciesResult] = {}


def finding_key(package: PackageFinding) -> str:
    return f"{package.ecosystem}:{package.name}:{package.requested_specifier or ''}:{package.source_file or ''}"


def set_session_result(org_id: int, result: VerifyDependenciesResult) -> None:
    _SESSION_RESULTS[org_id] = result


def _result_for_org(org_id: int) -> VerifyDependenciesResult:
    result = _SESSION_RESULTS.get(org_id)
    if result is None:
        raise PermissionError("not_found_or_forbidden")
    return result


def _finding_for_org(org_id: int, finding_id: str) -> PackageFinding:
    result = _result_for_org(org_id)
    for finding in result.blocked_packages + result.risky_packages:
        if finding_key(finding) == finding_id:
            return finding
    raise PermissionError("not_found_or_forbidden")


async def get_finding(org_id: int, finding_id: str) -> dict:
    return _finding_for_org(org_id, finding_id).model_dump(mode="json")


async def get_dep_path(org_id: int, finding_id: str, package: str) -> dict:
    _finding_for_org(org_id, finding_id)
    return {"available": False, "reason": "transitive analysis not implemented"}


async def get_advisory(org_id: int, advisory_id: str) -> dict:
    result = _result_for_org(org_id)
    for finding in result.blocked_packages + result.risky_packages:
        for advisory in finding.advisories:
            if advisory.id == advisory_id:
                return advisory.model_dump(mode="json")
    raise PermissionError("not_found_or_forbidden")


async def get_reachability(org_id: int, finding_id: str) -> dict:
    finding = _finding_for_org(org_id, finding_id)
    return {
        "static": None,
        "semantic": finding.semantic_reachability.model_dump(mode="json") if finding.semantic_reachability else None,
    }


async def get_scan_diff(org_id: int, repo: str, since: str | None = None) -> dict:
    _result_for_org(org_id)
    return {"available": False, "reason": "scan diff persistence not implemented"}


async def list_remediation_candidates(org_id: int, finding_id: str) -> list[dict]:
    finding = _finding_for_org(org_id, finding_id)
    return [candidate.model_dump(mode="json") for candidate in finding.remediation_candidates]


async def simulate_remediation(org_id: int, finding_id: str, candidate: dict) -> dict:
    finding = _finding_for_org(org_id, finding_id)
    for existing in finding.remediation_candidates:
        if existing.proposed_change == candidate:
            return {
                "verdict": existing.verification.verdict,
                "engine_confirms": existing.verification.verdict in {"allow", "warn"},
            }
    return {"available": False, "reason": "candidate not found"}


def make_sca_intelligence_tools(org_id: int) -> list[Any]:
    """Org-bound tool functions: org_id is bound at creation time."""

    async def tool_get_finding(args: dict[str, Any]) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": str(await get_finding(org_id, str(args["finding_id"])))}]}

    return [tool_get_finding]
