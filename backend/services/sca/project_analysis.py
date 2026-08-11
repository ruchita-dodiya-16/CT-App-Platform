from __future__ import annotations

from copy import deepcopy
from typing import Any, Iterable, Literal

from services.sca.models import DependencyRequest, VerifyDependenciesResult

SCA_FINDING_TYPE = "SCA"
_SCA_ARCHETYPE = "dependency_supply_chain_risk"


def _repo_slug(repo_full_name: str | None) -> str:
    slug = (repo_full_name or "").strip().replace("/", "_").strip("_")
    return slug or "project"


def _codebase_file_path(repo_slug: str, relative: str) -> str:
    rel = (relative or "").strip().replace("\\", "/").lstrip("./")
    if not rel:
        rel = "dependency-manifest"
    return f"{repo_slug}/codebase/{rel}"


_SEVERITY_ORDER = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
    "info": 0,
}
_CONFIDENCE_SCORES = {
    "high": 0.95,
    "medium": 0.75,
    "low": 0.5,
}


def dependency_requests_from_snapshot(snapshot: dict[str, Any] | None) -> list[DependencyRequest]:
    requests: list[DependencyRequest] = []
    for item in (snapshot or {}).get("dependencies") or []:
        ecosystem = str(item.get("ecosystem") or "unknown").lower()
        if ecosystem not in {"npm", "pypi", "unknown"}:
            ecosystem = "unknown"
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        requests.append(
            DependencyRequest(
                ecosystem=ecosystem,
                name=name,
                requested_specifier=item.get("version_or_specifier"),
                resolved_version=item.get("resolved_version"),
                dependency_group=item.get("dependency_group") or "unknown",
                source_file=item.get("source_file"),
            )
        )
    return requests


def changed_package_keys_from_requests(packages: Iterable[DependencyRequest]) -> list[str]:
    return sorted({_package_key(package.model_dump(mode="json")) for package in packages})


def build_sca_persistence_payload(
    result: VerifyDependenciesResult | dict[str, Any] | None,
    *,
    project_id: int,
    source: Literal["baseline", "pr"],
    run_id: int | None = None,
    pr_number: int | None = None,
    changed_package_keys: list[str] | None = None,
    repo_full_name: str | None = None,
) -> dict[str, Any] | None:
    if result is None:
        return None
    result_dict = _result_dict(result)
    return {
        "context": {
            "project_id": project_id,
            "source": source,
            "run_id": run_id,
            "pr_number": pr_number,
            "changed_package_keys": sorted(set(changed_package_keys or [])),
            "repo_location_slug": _repo_slug(repo_full_name),
        },
        "result": result_dict,
    }


def merge_sca_findings_into_threat_model(
    threat_model: dict[str, Any] | None,
    sca_findings: list[dict[str, Any]],
) -> dict[str, Any]:
    merged = deepcopy(threat_model or {})
    findings = list(merged.get("findings") or [])
    sca_titles = {finding.get("title") for finding in sca_findings}
    findings = [finding for finding in findings if finding.get("title") not in sca_titles]
    findings.extend(deepcopy(sca_findings))
    merged["findings"] = findings

    metadata = dict(merged.get("metadata") or {})
    metadata["total_findings"] = len(findings)
    merged["metadata"] = metadata
    return merged


def build_project_analysis_sca_findings(
    payload: dict[str, Any] | None,
    *,
    baseline_payload: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    if not payload:
        return []

    payload_context = dict(payload.get("context") or {})
    result = _result_from_payload(payload)
    grouped = _group_packages(_result_packages(result))
    baseline_grouped = _group_packages(_result_packages(_result_from_payload(baseline_payload)))
    changed_keys = set(payload_context.get("changed_package_keys") or grouped.keys())

    findings: list[dict[str, Any]] = []
    for key in sorted(grouped):
        pr_status = None
        if payload_context.get("source") == "pr":
            pr_status = "modified" if key in baseline_grouped else "introduced"
        findings.append(
            _project_analysis_finding(
                key=key,
                packages=grouped[key],
                payload=payload,
                pr_status=pr_status,
            )
        )

    if payload_context.get("source") == "pr":
        current_keys = set(grouped)
        for key in sorted(changed_keys & set(baseline_grouped) - current_keys):
            findings.append(
                _project_analysis_finding(
                    key=key,
                    packages=baseline_grouped[key],
                    payload=baseline_payload,
                    pr_status="mitigated",
                    force_fix="No action required. This PR removes the baseline SCA finding for this dependency.",
                )
            )
    return findings


def merge_sca_persistence_payloads(
    baseline_payload: dict[str, Any] | None,
    pr_payload: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if baseline_payload is None:
        return deepcopy(pr_payload)
    if pr_payload is None:
        return deepcopy(baseline_payload)

    baseline_context = dict((baseline_payload or {}).get("context") or {})
    pr_context = dict((pr_payload or {}).get("context") or {})
    baseline_result = _result_from_payload(baseline_payload)
    pr_result = _result_from_payload(pr_payload)

    changed_keys = set(pr_context.get("changed_package_keys") or _group_packages(_result_packages(pr_result)).keys())
    baseline_grouped = _group_packages(_result_packages(baseline_result))
    pr_grouped = _group_packages(_result_packages(pr_result))

    merged_blocked: dict[str, list[dict[str, Any]]] = {}
    merged_risky: dict[str, list[dict[str, Any]]] = {}

    for key, packages in baseline_grouped.items():
        if key in changed_keys:
            continue
        if _group_severity(packages) == "block":
            merged_blocked[key] = deepcopy(packages)
        else:
            merged_risky[key] = deepcopy(packages)

    for key, packages in pr_grouped.items():
        target = merged_blocked if _group_severity(packages) == "block" else merged_risky
        target[key] = deepcopy(packages)
        if target is merged_blocked:
            merged_risky.pop(key, None)
        else:
            merged_blocked.pop(key, None)

    merged_result = deepcopy(baseline_result)
    merged_result["blocked_packages"] = _flatten_grouped(merged_blocked)
    merged_result["risky_packages"] = _flatten_grouped(merged_risky)
    merged_result["safer_versions"] = _merge_recommendations(
        baseline_result.get("safer_versions") or [],
        pr_result.get("safer_versions") or [],
        changed_keys,
    )
    merged_result["safer_alternatives"] = _merge_recommendations(
        baseline_result.get("safer_alternatives") or [],
        pr_result.get("safer_alternatives") or [],
        changed_keys,
    )
    merged_result["reasons"] = sorted(
        {
            *[str(reason) for reason in baseline_result.get("reasons") or []],
            *[str(reason) for reason in pr_result.get("reasons") or []],
        }
    )
    merged_result["verdict"] = _verdict_for_result(merged_result)
    merged_result["summary"] = _summary_for_result(merged_result)
    metadata = dict(merged_result.get("metadata") or {})
    current_metadata = dict(pr_result.get("metadata") or {})
    if current_metadata.get("checked_at"):
        metadata["checked_at"] = current_metadata["checked_at"]
    if current_metadata.get("graph"):
        metadata["graph"] = current_metadata["graph"]
    merged_result["metadata"] = metadata

    return {
        "context": {
            **baseline_context,
            "source": "baseline",
            "changed_package_keys": [],
        },
        "result": merged_result,
    }


def _truncate_words(text: str, *, max_words: int = 40) -> str:
    words = str(text or "").strip().split()
    if len(words) <= max_words:
        return " ".join(words)
    return " ".join(words[:max_words]) + " …"


def _project_analysis_finding(
    *,
    key: str,
    packages: list[dict[str, Any]],
    payload: dict[str, Any] | None,
    pr_status: str | None,
    force_fix: str | None = None,
) -> dict[str, Any]:
    result = _result_from_payload(payload)
    payload_context = dict((payload or {}).get("context") or {})
    repo_slug = str(payload_context.get("repo_location_slug") or _repo_slug(None))
    package = _representative_package(packages)
    recommended_fix = _recommended_fix_for_key(result, key)
    locations = _locations_for_packages(packages, repo_slug=repo_slug)
    description = _truncate_words(_description_for_packages(packages))
    references = _references_for_packages(packages)
    exploitability = _first_present(packages, "exploitability")
    static_reachability = _first_present(packages, "static_reachability")
    semantic_reachability = _first_present(packages, "semantic_reachability")

    threat_description = _truncate_words(str(package.get("reason") or "").strip() or description)

    finding = {
        "title": f"SCA: {package.get('ecosystem', 'unknown')}:{package.get('name', 'unknown')}",
        "type": SCA_FINDING_TYPE,
        "category": SCA_FINDING_TYPE,
        "categories": [SCA_FINDING_TYPE, "Dependency Risk"],
        "archetype": _SCA_ARCHETYPE,
        "severity": _normalized_severity(package.get("severity")),
        "confidence": _confidence_score(package.get("confidence")),
        "threat_description": threat_description,
        "description": description,
        "locations": locations,
        "evidence": _evidence_for_packages(packages),
        "attack": {
            "entry": "Dependency manifest or lockfile",
            "path": _attack_path_for_packages(packages),
            "sink": "Runtime dependency resolution",
        },
        "exploit": _truncate_words(_exploit_text(packages), max_words=60),
        "impact": _truncate_words(
            str(package.get("reason") or "").strip() or "Introduces dependency risk into the project."
        ),
        "fix": force_fix or recommended_fix["text"],
        "references": references,
        "sca_details": {
            "package": {
                "ecosystem": package.get("ecosystem"),
                "name": package.get("name"),
                "requested_specifier": package.get("requested_specifier"),
                "resolved_version": package.get("resolved_version"),
            },
            "relationship": package.get("relationship"),
            "reason_codes": sorted({code for item in packages for code in item.get("reason_codes") or []}),
            "introduced_by": sorted({path for item in packages for path in item.get("introduced_by") or []}),
            "dependency_paths": _dependency_paths_for_packages(packages),
            "exploitability": exploitability,
            "static_reachability": static_reachability,
            "semantic_reachability": semantic_reachability,
            "graph_context": _first_present(packages, "graph_context"),
            "recommended_fix": recommended_fix,
            "occurrences": [_clean_package(package) for package in packages],
            "scan_context": dict((payload or {}).get("context") or {}),
        },
    }
    if pr_status:
        finding["pr_status"] = pr_status
    return finding


def _result_dict(result: VerifyDependenciesResult | dict[str, Any]) -> dict[str, Any]:
    if isinstance(result, VerifyDependenciesResult):
        return result.model_dump(mode="json")
    return deepcopy(result)


def _result_from_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    if not payload:
        return {}
    if "result" in payload and isinstance(payload["result"], dict):
        return deepcopy(payload["result"])
    return deepcopy(payload)


def _result_packages(result: dict[str, Any]) -> list[dict[str, Any]]:
    packages: list[dict[str, Any]] = []
    for package in deepcopy(result.get("blocked_packages") or []):
        package["_sca_group"] = "block"
        packages.append(package)
    for package in deepcopy(result.get("risky_packages") or []):
        package["_sca_group"] = "warn"
        packages.append(package)
    return packages


def _group_packages(packages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for package in packages:
        grouped.setdefault(_package_key(package), []).append(package)
    return grouped


def _package_key(package: dict[str, Any]) -> str:
    ecosystem = str(package.get("ecosystem") or "unknown").lower()
    name = str(package.get("name") or "unknown").lower()
    return f"{ecosystem}:{name}"


def _group_severity(packages: list[dict[str, Any]]) -> str:
    if any(package.get("_sca_group") == "block" for package in packages):
        return "block"
    if any(_normalized_severity(package.get("severity")) == "critical" for package in packages):
        return "block"
    if any(_normalized_severity(package.get("severity")) == "high" for package in packages):
        return "block"
    return "warn"


def _flatten_grouped(grouped: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    flattened: list[dict[str, Any]] = []
    for key in sorted(grouped):
        flattened.extend(deepcopy(grouped[key]))
    return flattened


def _merge_recommendations(
    baseline_items: list[dict[str, Any]],
    current_items: list[dict[str, Any]],
    changed_keys: set[str],
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for item in baseline_items:
        key = _package_key(item)
        if key in changed_keys:
            continue
        merged[key] = deepcopy(item)
    for item in current_items:
        merged[_package_key(item)] = deepcopy(item)
    return [merged[key] for key in sorted(merged)]


def _representative_package(packages: list[dict[str, Any]]) -> dict[str, Any]:
    return sorted(
        packages,
        key=lambda package: (
            -_SEVERITY_ORDER.get(str(package.get("severity") or "info").lower(), 0),
            str(package.get("source_file") or ""),
        ),
    )[0]


def _clean_package(package: dict[str, Any]) -> dict[str, Any]:
    cleaned = deepcopy(package)
    cleaned.pop("_sca_group", None)
    return cleaned


def _normalized_severity(value: Any) -> str:
    severity = str(value or "low").lower()
    if severity == "info":
        return "low"
    return severity if severity in {"critical", "high", "medium", "low"} else "low"


def _confidence_score(value: Any) -> float:
    return _CONFIDENCE_SCORES.get(str(value or "medium").lower(), 0.75)


def _locations_for_packages(packages: list[dict[str, Any]], *, repo_slug: str) -> list[dict[str, Any]]:
    locations: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for package in packages:
        source_file = str(package.get("source_file") or "").strip()
        if source_file and (source_file, "manifest") not in seen:
            seen.add((source_file, "manifest"))
            locations.append(
                {
                    "repo": repo_slug,
                    "file": _codebase_file_path(repo_slug, source_file),
                    "lines": "1-1",
                    "role": "manifest",
                }
            )
        for evidence in (package.get("static_reachability") or {}).get("evidence") or []:
            file_path = str(evidence.get("file") or "").strip()
            line = evidence.get("line") or 1
            role = str(evidence.get("kind") or "usage")
            key = (file_path, role)
            if file_path and key not in seen:
                seen.add(key)
                locations.append(
                    {
                        "repo": repo_slug,
                        "file": _codebase_file_path(repo_slug, file_path),
                        "lines": f"{line}-{line}",
                        "role": role.replace("_", " ")[:64],
                    }
                )
    if not locations:
        return [
            {
                "repo": repo_slug,
                "file": _codebase_file_path(repo_slug, "dependency-manifest"),
                "lines": "1-1",
                "role": "manifest",
            }
        ]
    return locations


def _description_for_packages(packages: list[dict[str, Any]]) -> str:
    package = _representative_package(packages)
    parts = [str(package.get("reason") or "").strip()]
    exploitability = package.get("exploitability") or {}
    if exploitability.get("explanation"):
        parts.append(str(exploitability["explanation"]).strip())
    static_reachability = package.get("static_reachability") or {}
    if static_reachability.get("explanation"):
        parts.append(str(static_reachability["explanation"]).strip())
    semantic = package.get("semantic_reachability") or {}
    augmentation = semantic.get("augmentation") or {}
    if augmentation.get("summary"):
        parts.append(str(augmentation["summary"]).strip())
    return " ".join(part for part in parts if part)


def _references_for_packages(packages: list[dict[str, Any]]) -> list[str]:
    references: list[str] = []
    seen: set[str] = set()
    for package in packages:
        for advisory in package.get("advisories") or []:
            url = str(advisory.get("url") or "").strip()
            if url and url not in seen:
                seen.add(url)
                references.append(url)
    return references


def _evidence_for_packages(packages: list[dict[str, Any]]) -> str:
    package = _representative_package(packages)
    advisory_ids = sorted(
        {
            str(advisory.get("id"))
            for item in packages
            for advisory in item.get("advisories") or []
            if advisory.get("id")
        }
    )
    reason_codes = sorted({code for item in packages for code in item.get("reason_codes") or []})
    fragments = [str(package.get("reason") or "").strip()]
    if advisory_ids:
        fragments.append(f"Advisories: {', '.join(advisory_ids)}.")
    if reason_codes:
        fragments.append(f"Signals: {', '.join(reason_codes)}.")
    return " ".join(fragment for fragment in fragments if fragment)


def _attack_path_for_packages(packages: list[dict[str, Any]]) -> list[str]:
    steps: list[str] = []
    for dependency_path in _dependency_paths_for_packages(packages):
        nodes = [str(node.get("name") or "").strip() for node in dependency_path.get("nodes") or []]
        chain = " -> ".join(node for node in nodes if node)
        if chain:
            steps.append(chain)
    if steps:
        return steps[:5]
    return ["Dependency introduced through project manifest"]


def _exploit_text(packages: list[dict[str, Any]]) -> str:
    package = _representative_package(packages)
    exploitability = package.get("exploitability") or {}
    level = str(exploitability.get("level") or "unknown").replace("_", " ")
    explanation = str(exploitability.get("explanation") or "").strip()
    if explanation:
        return explanation
    return f"Exploitability assessed as {level}."


def _dependency_paths_for_packages(packages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for package in packages:
        for dependency_path in package.get("dependency_paths") or []:
            signature = repr(dependency_path)
            if signature in seen:
                continue
            seen.add(signature)
            deduped.append(deepcopy(dependency_path))
    return deduped


def _recommended_fix_for_key(result: dict[str, Any], key: str) -> dict[str, Any]:
    for safer in result.get("safer_versions") or []:
        if _package_key(safer) == key:
            return {
                "kind": "version_upgrade",
                "version": safer.get("recommended_specifier"),
                "text": f"Upgrade to {safer.get('recommended_specifier')}.",
                "reason": safer.get("reason"),
            }
    for alternative in result.get("safer_alternatives") or []:
        specifier = alternative.get("recommended_specifier")
        suffix = f" {specifier}" if specifier else ""
        return_value = {
            "kind": "alternative",
            "alternative": alternative.get("alternative"),
            "version": specifier,
            "text": f"Replace with {alternative.get('alternative')}{suffix}.",
            "reason": alternative.get("reason"),
        }
        if _package_key(alternative) == key:
            return return_value
    return {
        "kind": "manual_review",
        "text": "Review advisories and upgrade to the nearest safe version.",
        "reason": None,
    }


def _first_present(packages: list[dict[str, Any]], key: str) -> Any:
    for package in packages:
        value = package.get(key)
        if value:
            return deepcopy(value)
    return None


def _verdict_for_result(result: dict[str, Any]) -> str:
    if result.get("blocked_packages"):
        return "block"
    if result.get("risky_packages"):
        return "warn"
    return "allow"


def _summary_for_result(result: dict[str, Any]) -> str:
    blocked = len(result.get("blocked_packages") or [])
    risky = len(result.get("risky_packages") or [])
    if blocked:
        return f"Dependency scan blocked {blocked} package(s) and warned on {risky}."
    if risky:
        return f"Dependency scan warned on {risky} package(s)."
    return "Dependency scan found no blocking dependency issues."
