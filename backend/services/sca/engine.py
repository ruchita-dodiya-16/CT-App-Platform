from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal

from services.sca._metrics import emit_metric
from services.sca.errors import (
    SCAOSVSourceError,
    SCARegistrySourceError,
    SCATotalSourceFailureError,
)
from services.sca.models import (
    AdvisoryRef,
    DependencyPath,
    DependencyRequest,
    EPSSSignal,
    ExploitabilitySignal,
    KEVSignal,
    PackageFinding,
    ProjectContext,
    ResultMetadata,
    SaferAlternative,
    SaferVersion,
    VerifyDependenciesResult,
)
from services.sca.osv_client import OSVAdvisory, OSVClient
from services.sca.popular_packages import load_popular_packages
from services.sca.registry_clients import NpmRegistryClient, PackageRegistryMetadata, PyPIRegistryClient
from services.sca.typosquat import TyposquatDetector
from services.sca.versioning import advisory_affects_request, normalize_name, parse_specifier, select_safer_version

if TYPE_CHECKING:
    from services.sca.exploitability import ExploitabilityClient
    from services.sca.reachability.analyzer import ReachabilityAnalyzer
    from services.sca.transitive import DependencyGraph, TransitiveAnalyzer


def _assert_envelope_contract() -> None:
    try:
        from ai_engine.sca_intelligence.envelope import LLMAugmentation
    except Exception:
        return
    assert LLMAugmentation.model_config.get("frozen") is True
    assert LLMAugmentation.model_config.get("extra") == "forbid"


_assert_envelope_contract()

_logger = logging.getLogger(__name__)
_BLOCKING_SEVERITIES = {"critical", "high"}
_WARNING_SEVERITIES = {"medium"}
_CAUTION_LICENSES = {"unknown", "unlicensed", "other", "proprietary"}
_SEVERITY_ORDER = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
_NPM_TRUSTED_SCOPES = ("@types/",)
_TRUST_WARNING_THRESHOLD = -3
_POPULAR_PACKAGE_WARNING_THRESHOLD = -3
_CONFIDENCE_ORDER = {"low": 0, "medium": 1, "high": 2}
_EXPLOITABILITY_RANK = {
    "known_exploited": 0,
    "high_epss": 1,
    "elevated_epss": 2,
    "low_epss": 3,
    "unknown": 4,
}
_REACHABILITY_RANK = {
    "likely_used": 0,
    "possibly_used": 1,
    "no_static_evidence": 2,
    "analysis_unavailable": 3,
    "unknown": 4,
}
_RELATIONSHIP_RANK = {"direct": 0, "transitive": 1, "unknown": 2}
_LOCKFILE_KIND_TO_DATA_SOURCE = {
    "package-lock": "package_lock",
    "poetry-lock": "poetry_lock",
    "pipfile-lock": "pipfile_lock",
    "requirements": "requirements",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _latency_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _source_latency(source: str, started: float, cache_hit: bool) -> None:
    _logger.info(
        "sca.source_latency source=%s latency_ms=%s cache_hit=%s",
        source,
        _latency_ms(started),
        cache_hit,
    )


# ---------------------------------------------------------------------------
# v3 feature flag readers
# ---------------------------------------------------------------------------


def _flag_enabled(name: str) -> bool:
    return os.getenv(name, "").strip().lower() == "true"


def _transitive_enabled() -> bool:
    return _flag_enabled("MCP_SECURITY_SCA_TRANSITIVE_ENABLED")


def _exploitability_enabled() -> bool:
    return _flag_enabled("MCP_SECURITY_SCA_EXPLOITABILITY_ENABLED")


def _reachability_enabled() -> bool:
    return _flag_enabled("MCP_SECURITY_SCA_REACHABILITY_ENABLED")


# ---------------------------------------------------------------------------
# Existing helpers (preserved)
# ---------------------------------------------------------------------------


def _highest_severity(advisories: list[OSVAdvisory]) -> Literal["critical", "high", "medium", "low", "info"]:
    value = max(
        (item.severity for item in advisories), key=lambda item: _SEVERITY_ORDER.get(item, 0), default="unknown"
    )
    return "info" if value == "unknown" else value  # type: ignore[return-value]


def _advisory_refs(advisories: list[OSVAdvisory]) -> list[AdvisoryRef]:
    return [
        AdvisoryRef(
            id=item.id,
            severity="info" if item.severity == "unknown" else item.severity,
            fixed_versions=item.fixed_versions,
            url=item.url,
            aliases=list(item.aliases),
        )
        for item in advisories
    ]


def _reason_codes(packages: list[PackageFinding]) -> list[str]:
    codes: list[str] = []
    for package in packages:
        for code in package.reason_codes:
            if code not in codes:
                codes.append(code)
    return codes[:16]


def _finding_key(package: PackageFinding) -> tuple[str, str, str | None, str | None]:
    return (package.ecosystem, package.name, package.requested_specifier, package.source_file)


def _finding_identity(package: PackageFinding) -> tuple[str, str, str | None, str | None]:
    return _finding_key(package)


def _merge_reason(existing: str, new: str) -> str:
    if existing == new or new in existing:
        return existing
    merged = f"{existing} {new}"
    return merged[:1024]


def _append_finding(target: list[PackageFinding], finding: PackageFinding) -> None:
    for existing in target:
        if _finding_key(existing) != _finding_key(finding):
            continue
        existing.reason_codes = list(dict.fromkeys([*existing.reason_codes, *finding.reason_codes]))
        existing.reason = _merge_reason(existing.reason, finding.reason)
        if _SEVERITY_ORDER.get(finding.severity, 0) > _SEVERITY_ORDER.get(existing.severity, 0):
            existing.severity = finding.severity
        if _CONFIDENCE_ORDER.get(finding.confidence, 0) > _CONFIDENCE_ORDER.get(existing.confidence, 0):
            existing.confidence = finding.confidence
        existing_advisory_ids = {item.id for item in existing.advisories}
        existing.advisories.extend(item for item in finding.advisories if item.id not in existing_advisory_ids)
        if finding.relationship != "unknown" and existing.relationship == "unknown":
            existing.relationship = finding.relationship
        if finding.dependency_paths and not existing.dependency_paths:
            existing.dependency_paths = list(finding.dependency_paths)
        if finding.introduced_by and not existing.introduced_by:
            existing.introduced_by = list(finding.introduced_by)
        if finding.graph_context is not None and existing.graph_context is None:
            existing.graph_context = finding.graph_context
        if finding.exploitability is not None and existing.exploitability is None:
            existing.exploitability = finding.exploitability
        return
    target.append(finding)


def _has_finding(
    target: list[PackageFinding], *, ecosystem: str, name: str, requested_specifier: str | None, source_file: str | None
) -> bool:
    return any(_finding_key(item) == (ecosystem, name, requested_specifier, source_file) for item in target)


def _summary(verdict: str, blocked_count: int, risky_count: int) -> str:
    if verdict == "allow":
        return "Allowed all requested packages."
    if verdict == "block":
        return f"Blocked {blocked_count} package{'s' if blocked_count != 1 else ''} and warned on {risky_count} package{'s' if risky_count != 1 else ''}."
    return f"Warned on {risky_count} package{'s' if risky_count != 1 else ''}."


def _registry_client(
    ecosystem: Literal["npm", "pypi"],
    *,
    npm: NpmRegistryClient | None,
    pypi: PyPIRegistryClient | None,
    redis_client: Any | None,
) -> NpmRegistryClient | PyPIRegistryClient:
    if ecosystem == "npm":
        return npm or NpmRegistryClient(redis_client=redis_client)
    return pypi or PyPIRegistryClient(redis_client=redis_client)


def _registry_source(ecosystem: Literal["npm", "pypi"]) -> Literal["npm_registry", "pypi_registry"]:
    return "npm_registry" if ecosystem == "npm" else "pypi_registry"


def _deprecated_for_security(metadata: PackageRegistryMetadata) -> bool:
    text = (metadata.deprecated_reason or "").lower()
    return metadata.deprecated and any(token in text for token in ("security", "vulnerab", "malicious", "compromised"))


def _package_age_days(metadata: PackageRegistryMetadata, checked_at: datetime) -> int | None:
    if metadata.source == "npm_registry":
        published = metadata.created_at
    else:
        published = metadata.created_at or (min(metadata.release_dates.values()) if metadata.release_dates else None)
    if published is None:
        return None
    return (checked_at - published.astimezone(timezone.utc)).days


def _is_popular_package(ecosystem: Literal["npm", "pypi"], name: str, popular_packages: dict[str, list[str]]) -> bool:
    if ecosystem == "npm" and any(name.startswith(scope) for scope in _NPM_TRUSTED_SCOPES):
        return True
    return name in set(popular_packages.get(ecosystem, []))


def _trust_warning_codes(
    *,
    ecosystem: Literal["npm", "pypi"],
    name: str,
    metadata: PackageRegistryMetadata,
    parsed_kind: str,
    resolved_version: str | None,
    checked_at: datetime,
    popular_packages: dict[str, list[str]],
) -> tuple[list[str], Literal["high", "medium", "low"]]:
    positive_score = 0
    risk_score = 0
    weak_codes: list[str] = []
    strong_codes: list[str] = []

    is_popular = _is_popular_package(ecosystem, name, popular_packages)
    _logger.info(
        "sca.trust_popularity ecosystem=%s package=%s is_popular_package=%s npm_count=%s pypi_count=%s",
        ecosystem,
        name,
        is_popular,
        len(popular_packages.get("npm", [])),
        len(popular_packages.get("pypi", [])),
    )

    age_days = _package_age_days(metadata, checked_at)
    if age_days is not None:
        if age_days >= 365:
            positive_score += 3
        elif age_days >= 90:
            positive_score += 1
        elif age_days < 30:
            risk_score += 4
            strong_codes.append("new_package")

    if is_popular:
        positive_score += 4
    if metadata.repository_url or metadata.homepage_url:
        positive_score += 1
    elif age_days is not None and age_days < 90:
        risk_score += 1
        weak_codes.append("provenance_metadata_incomplete")
    if metadata.maintainer_count is not None:
        if metadata.maintainer_count >= 2:
            positive_score += 1
        else:
            risk_score += 1
            weak_codes.append("limited_maintainer_signal")
    if metadata.license:
        if metadata.license.strip().lower() in _CAUTION_LICENSES:
            risk_score += 1
            weak_codes.append("license_metadata_incomplete")
        else:
            positive_score += 1
    if parsed_kind == "unpinned" and not resolved_version:
        risk_score += 2
        weak_codes.append("unpinned_unverified_latest")

    trust_score = positive_score - risk_score
    codes = list(dict.fromkeys([*strong_codes, *weak_codes]))
    should_warn = False
    if strong_codes and (weak_codes or trust_score < 0):
        should_warn = True
    elif len(set(weak_codes)) >= 3 and trust_score <= _TRUST_WARNING_THRESHOLD:
        should_warn = True
    elif "unpinned_unverified_latest" in weak_codes and trust_score < 0:
        should_warn = True

    if should_warn and is_popular:
        has_very_strong_evidence = (
            "new_package" in strong_codes
            and len(set(weak_codes)) >= 3
            and trust_score <= _POPULAR_PACKAGE_WARNING_THRESHOLD
        )
        if not has_very_strong_evidence:
            _logger.info(
                "sca.trust_warning.suppressed_popular ecosystem=%s package=%s codes=%s trust_score=%s",
                ecosystem,
                name,
                ",".join(codes),
                trust_score,
            )
            return [], "low"

    if not should_warn:
        return [], "low"
    confidence: Literal["high", "medium", "low"] = "high" if strong_codes else "medium"
    return codes, confidence


# ---------------------------------------------------------------------------
# v3 helpers
# ---------------------------------------------------------------------------


def _merge_dependency_requests(
    direct: list[DependencyRequest],
    graph: list[DependencyRequest],
) -> list[DependencyRequest]:
    seen: dict[tuple[str, str, str, str], DependencyRequest] = {}

    def _key(req: DependencyRequest) -> tuple[str, str, str, str]:
        if req.ecosystem in {"npm", "pypi"}:
            normalized = normalize_name(ecosystem=req.ecosystem, name=req.name)
        else:
            normalized = req.name
        return (
            req.ecosystem,
            normalized,
            req.resolved_version or req.requested_specifier or "",
            req.source_file or "",
        )

    for req in direct:
        seen.setdefault(_key(req), req)
    for req in graph:
        seen.setdefault(_key(req), req)
    items = list(seen.values())
    items.sort(
        key=lambda r: (
            r.ecosystem,
            r.name,
            r.resolved_version or "",
            r.requested_specifier or "",
            r.source_file or "",
        )
    )
    return items


def _dependency_requests_from_graph(graph: "DependencyGraph | None") -> list[DependencyRequest]:
    if graph is None:
        return []
    requests: list[DependencyRequest] = []
    for _, node in sorted(
        graph.nodes.items(),
        key=lambda kv: (
            kv[1].ecosystem,
            kv[0][0],
            kv[0][1] or "",
            kv[1].source_file or "",
        ),
    ):
        requests.append(
            DependencyRequest(
                ecosystem=node.ecosystem,
                name=node.name,
                requested_specifier=(
                    f"=={node.version}" if (node.ecosystem == "pypi" and node.version) else node.version
                ),
                resolved_version=node.version,
                dependency_group=node.dependency_group,
                source_file=node.source_file,
            )
        )
    return requests


def _attach_graph_context(finding: PackageFinding, *, graph: "DependencyGraph | None") -> PackageFinding:
    if graph is None:
        return finding
    finding.graph_context = graph.metadata
    return finding


def _introduced_by(paths: list[DependencyPath]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for path in paths:
        if not path.nodes:
            continue
        root = path.nodes[0]
        ident = f"{root.ecosystem}:{root.name}@{root.version or ''}"
        if ident in seen:
            continue
        seen.add(ident)
        out.append(ident)
        if len(out) >= 16:
            break
    return out


def _attach_exploitability(
    *,
    advisory_refs: list[AdvisoryRef],
    client: "ExploitabilityClient",
    redis_client: Any | None,
    verify_only: bool,
    source_failures: list[dict[str, str]],
) -> list[AdvisoryRef]:
    for ref in advisory_refs:
        if ref.exploitability is not None:
            continue
        try:
            result = client.lookup(
                advisory_id=ref.id,
                aliases=list(ref.aliases),
                redis_client=redis_client,
                verify_only=verify_only,
            )
        except Exception as exc:
            _logger.warning(
                "sca.exploitability.lookup_failed advisory_id=%s error_class=%s",
                ref.id,
                exc.__class__.__name__,
            )
            source_failures.append({"source": "exploitability", "error_class": exc.__class__.__name__})
            continue
        ref.exploitability = result.signal
        for failure in result.source_failures:
            if failure not in source_failures:
                source_failures.append(failure)
    return advisory_refs


def _aggregate_exploitability(advisories: list[AdvisoryRef]) -> ExploitabilitySignal | None:
    signals = [ref.exploitability for ref in advisories if ref.exploitability is not None]
    if not signals:
        return None
    chosen_level = "unknown"
    chosen_rank = _EXPLOITABILITY_RANK["unknown"]
    epss_by_cve: dict[str, EPSSSignal] = {}
    kev_by_cve: dict[str, KEVSignal] = {}
    for signal in signals:
        rank = _EXPLOITABILITY_RANK.get(signal.level, _EXPLOITABILITY_RANK["unknown"])
        if rank < chosen_rank:
            chosen_rank = rank
            chosen_level = signal.level
        for entry in signal.epss:
            if entry.cve_id not in epss_by_cve:
                epss_by_cve[entry.cve_id] = entry
        for entry in signal.kev:
            if entry.cve_id not in kev_by_cve:
                kev_by_cve[entry.cve_id] = entry
    explanation_map: dict[str, str] = {
        "known_exploited": "CISA KEV lists at least one advisory CVE as exploited in the wild.",
        "high_epss": "EPSS indicates high probability of exploitation for at least one advisory CVE.",
        "elevated_epss": "EPSS indicates elevated exploitation likelihood for at least one advisory CVE.",
        "low_epss": "EPSS is available but below elevated thresholds.",
        "unknown": "No EPSS or KEV signal was available for advisory CVEs.",
    }
    epss_sorted = sorted(epss_by_cve.values(), key=lambda item: item.cve_id)[:16]
    kev_sorted = sorted(kev_by_cve.values(), key=lambda item: item.cve_id)[:16]
    return ExploitabilitySignal(
        level=chosen_level,  # type: ignore[arg-type]
        epss=epss_sorted,
        kev=kev_sorted,
        explanation=explanation_map.get(chosen_level, "")[:512],
    )


def _confidence_with_exploitability(
    base: Literal["high", "medium", "low"],
    signal: ExploitabilitySignal | None,
) -> Literal["high", "medium", "low"]:
    if base == "high":
        return "high"
    if signal is None:
        return base
    if signal.level in {"known_exploited", "high_epss"}:
        return "high"
    if signal.level == "elevated_epss" and base == "low":
        return "medium"
    return base


def _rank_safer_versions(
    values: list[SaferVersion],
    *,
    findings: list[PackageFinding],
) -> list[SaferVersion]:
    finding_index: dict[tuple[str, str], PackageFinding] = {}
    for finding in findings:
        key = (finding.ecosystem, finding.name)
        existing = finding_index.get(key)
        if existing is None:
            finding_index[key] = finding
            continue
        existing_rank = _safer_version_ranking_tuple(existing)
        candidate_rank = _safer_version_ranking_tuple(finding)
        if candidate_rank < existing_rank:
            finding_index[key] = finding

    def _sort_key(item: SaferVersion) -> tuple[int, int, int, str, str, str]:
        finding = finding_index.get((item.ecosystem, item.name))
        exploit_rank = _exploitability_rank_for_finding(finding) if finding else _EXPLOITABILITY_RANK["unknown"]
        reachability_rank = _reachability_rank_for_finding(finding)
        relationship = finding.relationship if finding is not None else "unknown"
        relationship_rank = _RELATIONSHIP_RANK.get(relationship, _RELATIONSHIP_RANK["unknown"])
        return (
            exploit_rank,
            reachability_rank,
            relationship_rank,
            item.ecosystem,
            item.name,
            item.recommended_specifier,
        )

    return sorted(values, key=_sort_key)


def _exploitability_rank_for_finding(finding: PackageFinding | None) -> int:
    if finding is None or finding.exploitability is None:
        return _EXPLOITABILITY_RANK["unknown"]
    return _EXPLOITABILITY_RANK.get(finding.exploitability.level, _EXPLOITABILITY_RANK["unknown"])


def _reachability_rank_for_finding(finding: PackageFinding | None) -> int:
    if finding is None or finding.static_reachability is None:
        return _REACHABILITY_RANK["unknown"]
    return _REACHABILITY_RANK.get(finding.static_reachability.label, _REACHABILITY_RANK["unknown"])


def _safer_version_ranking_tuple(finding: PackageFinding) -> tuple[int, int, int]:
    return (
        _exploitability_rank_for_finding(finding),
        _reachability_rank_for_finding(finding),
        _RELATIONSHIP_RANK.get(finding.relationship, _RELATIONSHIP_RANK["unknown"]),
    )


# ---------------------------------------------------------------------------
# Engine entry point
# ---------------------------------------------------------------------------


def verify_dependencies(
    *,
    org_id: int,
    user_id: int | None,
    source: Literal["mcp", "pr"],
    install_command: str | None,
    package_manager: str,
    packages: list[DependencyRequest],
    project_context: ProjectContext | None = None,
    now: Callable[[], datetime] | None = None,
    redis_client: Any | None = None,
    osv: OSVClient | None = None,
    npm: NpmRegistryClient | None = None,
    pypi: PyPIRegistryClient | None = None,
    typosquat: TyposquatDetector | None = None,
    verify_only: bool = False,
    dependency_graph: "DependencyGraph | None" = None,
    source_files: dict[str, str] | None = None,
    transitive_analyzer: "TransitiveAnalyzer | None" = None,
    exploitability_client: "ExploitabilityClient | None" = None,
    reachability_analyzer: "ReachabilityAnalyzer | None" = None,
) -> VerifyDependenciesResult:
    started = time.perf_counter()
    checked_at = (now or _utcnow)()
    repo = project_context.repo_full_name if project_context else ""
    branch = project_context.branch if project_context else ""
    _logger.info(
        "mcp_security.verify_dependencies.entry source=%s org_id=%s user_id=%s package_count=%s package_manager=%s repo=%s branch=%s",
        source,
        org_id,
        user_id,
        len(packages),
        package_manager,
        repo or "",
        branch or "",
    )
    if not verify_only:
        emit_metric(
            "sca_verify_dependencies_requests_total", labels={"source": source, "package_manager": package_manager}
        )

    data_sources: list[str] = []
    cache_values: list[bool] = []
    source_failures: list[dict[str, str]] = []
    blocked_packages: list[PackageFinding] = []
    risky_packages: list[PackageFinding] = []
    safer_versions: list[SaferVersion] = []
    safer_alternatives: list[SaferAlternative] = []
    reasons: list[str] = []
    popular_packages = load_popular_packages()
    typo_detector = typosquat or TyposquatDetector(
        popular_packages=popular_packages,
        redis_client=redis_client,
    )
    engine_capabilities: list[str] = []

    # Phase 1: Build or accept dependency graph (transitive analysis).
    graph: "DependencyGraph | None" = dependency_graph if _transitive_enabled() else None
    graph_packages: list[DependencyRequest] = []
    transitive_ran = False
    if graph is None and source_files and _transitive_enabled():
        from services.sca.transitive import DefaultTransitiveAnalyzer

        analyzer = transitive_analyzer or DefaultTransitiveAnalyzer()
        try:
            build = analyzer.build(
                files=source_files,
                package_manager=package_manager,
                verify_only=verify_only,
            )
        except Exception as exc:
            _logger.warning("sca.transitive.build_failed error_class=%s", exc.__class__.__name__)
            build = None  # type: ignore[assignment]
        if build is not None:
            graph = build.graph
            graph_packages = list(build.packages)
            transitive_ran = True
    elif graph is not None:
        graph_packages = _dependency_requests_from_graph(graph)
        transitive_ran = True

    if transitive_ran and graph is not None:
        ds = _LOCKFILE_KIND_TO_DATA_SOURCE.get(graph.metadata.lockfile_kind)
        if ds and ds not in data_sources:
            data_sources.append(ds)
        if "transitive" not in engine_capabilities:
            engine_capabilities.append("transitive")

    analysis_packages = _merge_dependency_requests(packages, graph_packages)

    # Optional default exploitability client if flag is on and not provided.
    runtime_exploit_client: "ExploitabilityClient | None" = exploitability_client
    if _exploitability_enabled() and runtime_exploit_client is None:
        from services.sca.exploitability import DefaultExploitabilityClient

        runtime_exploit_client = DefaultExploitabilityClient()
    epss_attached_any = False
    kev_attached_any = False

    for request in analysis_packages:
        if request.ecosystem not in {"npm", "pypi"}:
            risky_packages.append(
                PackageFinding(
                    ecosystem=request.ecosystem,
                    name=request.name,
                    requested_specifier=request.requested_specifier,
                    resolved_version=request.resolved_version,
                    severity="medium",
                    reason_codes=["unsupported_ecosystem"],
                    confidence="medium",
                    reason="Unsupported dependency ecosystem.",
                    source_file=request.source_file,
                )
            )
            reasons.append(f"Unsupported ecosystem for {request.name}.")
            continue

        ecosystem: Literal["npm", "pypi"] = request.ecosystem
        normalized_name = normalize_name(ecosystem=ecosystem, name=request.name)
        parsed = parse_specifier(ecosystem=ecosystem, specifier=request.resolved_version or request.requested_specifier)
        resolved_version = request.resolved_version or parsed.exact_version
        package_key = f"{ecosystem}:{normalized_name}"
        registry_metadata: PackageRegistryMetadata | None = None
        registry_failed = False
        osv_failed = False

        relationship = _relationship_for_request(graph=graph, name=normalized_name, version=resolved_version)
        dependency_paths = _paths_for_request(graph=graph, name=normalized_name, version=resolved_version)
        introduced_by = _introduced_by(dependency_paths)
        graph_metadata = graph.metadata if graph is not None else None

        registry_started = time.perf_counter()
        registry_source = _registry_source(ecosystem)
        try:
            registry_metadata = _registry_client(
                ecosystem,
                npm=npm,
                pypi=pypi,
                redis_client=redis_client,
            ).get_package_metadata(normalized_name)
            if registry_source not in data_sources:
                data_sources.append(registry_source)
            cache_values.append(bool(registry_metadata.from_cache) if registry_metadata else False)
            _source_latency(
                registry_source, registry_started, bool(registry_metadata.from_cache) if registry_metadata else False
            )
        except SCARegistrySourceError as exc:
            registry_failed = True
            source_failures.append({"source": registry_source, "error_class": exc.__class__.__name__})
            _logger.warning(
                "sca.source_failure source=%s error_class=%s package=%s partial=%s",
                registry_source,
                exc.__class__.__name__,
                package_key,
                True,
            )

        if registry_metadata is None and not registry_failed:
            finding = PackageFinding(
                ecosystem=ecosystem,
                name=normalized_name,
                requested_specifier=request.requested_specifier,
                resolved_version=resolved_version,
                severity="critical",
                reason_codes=["package_not_in_registry"],
                confidence="high",
                reason="Package does not exist in the expected registry.",
                source_file=request.source_file,
                relationship=relationship,
                dependency_paths=dependency_paths,
                introduced_by=introduced_by,
                graph_context=graph_metadata,
            )
            _append_finding(blocked_packages, finding)
            reasons.append(f"Package not found in registry: {package_key}.")

        osv_started = time.perf_counter()
        advisories: list[OSVAdvisory] = []
        try:
            advisory_set = (osv or OSVClient(redis_client=redis_client)).query(
                ecosystem=ecosystem,
                name=normalized_name,
                version=resolved_version,
            )
            advisories = advisory_set.advisories
            if "osv" not in data_sources:
                data_sources.append("osv")
            cache_values.append(advisory_set.from_cache)
            _source_latency("osv", osv_started, advisory_set.from_cache)
        except SCAOSVSourceError as exc:
            osv_failed = True
            source_failures.append({"source": "osv", "error_class": exc.__class__.__name__})
            _logger.warning(
                "sca.source_failure source=%s error_class=%s package=%s partial=%s",
                "osv",
                exc.__class__.__name__,
                package_key,
                True,
            )

        if registry_failed and osv_failed:
            if not verify_only:
                emit_metric(
                    "sca_verify_dependencies_error_rate",
                    labels={"source": source, "error_type": "SCATotalSourceFailureError"},
                )
            raise SCATotalSourceFailureError(f"all SCA sources failed for {package_key}")

        typo_match = typo_detector.detect(ecosystem=ecosystem, name=normalized_name)
        if typo_match is not None:
            finding = PackageFinding(
                ecosystem=ecosystem,
                name=normalized_name,
                requested_specifier=request.requested_specifier,
                resolved_version=resolved_version,
                severity="critical",
                reason_codes=["possible_typosquat"],
                confidence="high",
                reason=f"Package name is highly similar to popular package {typo_match.target_name}.",
                source_file=request.source_file,
                relationship=relationship,
                dependency_paths=dependency_paths,
                introduced_by=introduced_by,
                graph_context=graph_metadata,
            )
            _append_finding(blocked_packages, finding)
            safer_alternatives.append(
                SaferAlternative(
                    ecosystem=ecosystem,
                    name=normalized_name,
                    alternative=typo_match.target_name,
                    recommended_specifier=None,
                    reason="Likely intended package.",
                )
            )
            reasons.append(f"Likely typosquat: {normalized_name} resembles {typo_match.target_name}.")

        if advisories:
            applicable_advisories = [
                item
                for item in advisories
                if item.is_malicious
                or advisory_affects_request(
                    ecosystem=ecosystem,
                    requested_specifier=request.requested_specifier,
                    resolved_version=resolved_version,
                    affected_ranges=item.affected_ranges,
                    fixed_versions=item.fixed_versions,
                )
            ]
            blocking_advisories = [
                item
                for item in applicable_advisories
                if item.is_malicious
                or item.severity in _BLOCKING_SEVERITIES
                or item.reason_code == "yanked_or_withdrawn"
            ]
            warning_advisories = [item for item in applicable_advisories if item.severity in _WARNING_SEVERITIES]
            selected_advisories = blocking_advisories or warning_advisories
            if selected_advisories:
                reason_code = (
                    "malicious_package"
                    if any(item.is_malicious for item in selected_advisories)
                    else "known_vulnerability"
                )
                target = blocked_packages if blocking_advisories else risky_packages
                severity = "critical" if reason_code == "malicious_package" else _highest_severity(selected_advisories)

                advisory_refs = _advisory_refs(selected_advisories)
                if _exploitability_enabled() and runtime_exploit_client is not None:
                    advisory_refs = _attach_exploitability(
                        advisory_refs=advisory_refs,
                        client=runtime_exploit_client,
                        redis_client=redis_client,
                        verify_only=verify_only,
                        source_failures=source_failures,
                    )
                finding_exploitability = _aggregate_exploitability(advisory_refs)
                if finding_exploitability is not None:
                    if finding_exploitability.epss:
                        epss_attached_any = True
                    if finding_exploitability.kev:
                        kev_attached_any = True
                base_confidence: Literal["high", "medium", "low"] = "high"
                final_confidence = _confidence_with_exploitability(base_confidence, finding_exploitability)

                finding = PackageFinding(
                    ecosystem=ecosystem,
                    name=normalized_name,
                    requested_specifier=request.requested_specifier,
                    resolved_version=resolved_version,
                    severity=severity,
                    reason_codes=[reason_code],
                    confidence=final_confidence,
                    reason="Requested version is affected by known advisories.",
                    advisories=advisory_refs,
                    source_file=request.source_file,
                    relationship=relationship,
                    dependency_paths=dependency_paths,
                    introduced_by=introduced_by,
                    graph_context=graph_metadata,
                    exploitability=finding_exploitability,
                )
                _append_finding(target, finding)
                fixed_versions = [version for item in selected_advisories for version in item.fixed_versions]
                affected_ranges = [
                    affected_range for item in selected_advisories for affected_range in item.affected_ranges
                ]
                safer = select_safer_version(
                    ecosystem=ecosystem,
                    current_specifier=request.requested_specifier or resolved_version,
                    fixed_versions=fixed_versions,
                    available_versions=registry_metadata.versions if registry_metadata else [],
                    affected_ranges=affected_ranges,
                )
                if safer:
                    prefix = (
                        "==" if ecosystem == "pypi" and (request.requested_specifier or "").startswith("==") else ""
                    )
                    base_reason = "First fixed version found in advisory data."
                    if relationship == "transitive":
                        introducing = introduced_by[0] if introduced_by else "lockfile resolution"
                        base_reason = (
                            f"Transitive dependency introduced by {introducing}; "
                            "update the introducing dependency or lockfile."
                        )
                    safer_versions.append(
                        SaferVersion(
                            ecosystem=ecosystem,
                            name=normalized_name,
                            current_specifier=request.requested_specifier or resolved_version,
                            recommended_specifier=f"{prefix}{safer}",
                            reason=base_reason,
                        )
                    )
                reasons.append(f"Known vulnerable version requested: {normalized_name}.")

        if registry_metadata is not None:
            if registry_metadata.yanked_versions and resolved_version in registry_metadata.yanked_versions:
                finding = PackageFinding(
                    ecosystem=ecosystem,
                    name=normalized_name,
                    requested_specifier=request.requested_specifier,
                    resolved_version=resolved_version,
                    severity="critical",
                    reason_codes=["yanked_or_withdrawn"],
                    confidence="high",
                    reason="Requested version is yanked or withdrawn.",
                    source_file=request.source_file,
                    relationship=relationship,
                    dependency_paths=dependency_paths,
                    introduced_by=introduced_by,
                    graph_context=graph_metadata,
                )
                _append_finding(blocked_packages, finding)
                reasons.append(f"Yanked or withdrawn version requested: {package_key}.")
            if _deprecated_for_security(registry_metadata):
                finding = PackageFinding(
                    ecosystem=ecosystem,
                    name=normalized_name,
                    requested_specifier=request.requested_specifier,
                    resolved_version=resolved_version,
                    severity="critical",
                    reason_codes=["deprecated_for_security"],
                    confidence="high",
                    reason="Package is deprecated for security reasons.",
                    source_file=request.source_file,
                    relationship=relationship,
                    dependency_paths=dependency_paths,
                    introduced_by=introduced_by,
                    graph_context=graph_metadata,
                )
                _append_finding(blocked_packages, finding)
                if registry_metadata.replacement_name:
                    safer_alternatives.append(
                        SaferAlternative(
                            ecosystem=ecosystem,
                            name=normalized_name,
                            alternative=registry_metadata.replacement_name,
                            recommended_specifier=None,
                            reason="Registry metadata names this replacement.",
                        )
                    )
                reasons.append(f"Package deprecated for security: {package_key}.")

            warning_codes, warning_confidence = _trust_warning_codes(
                ecosystem=ecosystem,
                name=normalized_name,
                metadata=registry_metadata,
                parsed_kind=parsed.kind,
                resolved_version=resolved_version,
                checked_at=checked_at,
                popular_packages=popular_packages,
            )
            if (
                warning_codes
                and not _has_finding(
                    blocked_packages,
                    ecosystem=ecosystem,
                    name=normalized_name,
                    requested_specifier=request.requested_specifier,
                    source_file=request.source_file,
                )
                and not _has_finding(
                    risky_packages,
                    ecosystem=ecosystem,
                    name=normalized_name,
                    requested_specifier=request.requested_specifier,
                    source_file=request.source_file,
                )
            ):
                finding = PackageFinding(
                    ecosystem=ecosystem,
                    name=normalized_name,
                    requested_specifier=request.requested_specifier,
                    resolved_version=resolved_version,
                    severity="medium",
                    reason_codes=list(dict.fromkeys(warning_codes)),
                    confidence=warning_confidence,
                    reason="Package has multiple dependency trust uncertainty signals.",
                    source_file=request.source_file,
                    relationship=relationship,
                    dependency_paths=dependency_paths,
                    introduced_by=introduced_by,
                    graph_context=graph_metadata,
                )
                _append_finding(risky_packages, finding)
                reasons.append(f"Dependency trust warning signals for {package_key}.")

        for package in blocked_packages:
            if not verify_only:
                emit_metric(
                    "sca_verify_dependencies_top_blocked_packages",
                    labels={"package": f"{package.ecosystem}:{package.name}"},
                )

    verdict: Literal["allow", "warn", "block"] = (
        "block" if blocked_packages else ("warn" if risky_packages else "allow")
    )

    # Phase 5/6: Static reachability runs after verdict; hints only.
    reachability_ran = False
    if _reachability_enabled() and source_files:
        from services.sca.reachability.analyzer import (
            DefaultReachabilityAnalyzer,
        )
        from services.sca.reachability.analyzer import (
            finding_key as _reach_finding_key,
        )

        analyzer = reachability_analyzer or DefaultReachabilityAnalyzer()
        try:
            reach_result = analyzer.analyze(
                findings=blocked_packages + risky_packages,
                source_files=source_files,
                verify_only=verify_only,
            )
        except Exception as exc:
            _logger.warning("sca.reachability.analysis_failed error_class=%s", exc.__class__.__name__)
            reach_result = None  # type: ignore[assignment]
        if reach_result is not None:
            reachability_ran = True
            for finding in blocked_packages + risky_packages:
                hint = reach_result.hints.get(_reach_finding_key(finding))
                if hint is not None:
                    finding.static_reachability = hint

    # Phase 7: deterministic safer ranking.
    safer_versions = _rank_safer_versions(safer_versions, findings=blocked_packages + risky_packages)

    if epss_attached_any and "epss" not in data_sources:
        data_sources.append("epss")
    if kev_attached_any and "kev" not in data_sources:
        data_sources.append("kev")
    if reachability_ran and "static_reachability" not in data_sources:
        data_sources.append("static_reachability")
    if reachability_ran and "reachability" not in engine_capabilities:
        engine_capabilities.append("reachability")

    latency_ms = _latency_ms(started)
    if any(cache_values) and "cache" not in data_sources:
        data_sources.append("cache")

    v3_active = (
        transitive_ran
        or reachability_ran
        or epss_attached_any
        or kev_attached_any
        or any(p.exploitability is not None for p in blocked_packages + risky_packages)
        or any(p.relationship != "unknown" for p in blocked_packages + risky_packages)
    )
    engine_version: Literal["sca-v1", "sca-v2.5", "sca-v3.0"] = "sca-v3.0" if v3_active else "sca-v1"

    metadata = ResultMetadata(
        checked_at=_iso_utc(checked_at),
        engine_version=engine_version,
        data_sources=data_sources,  # type: ignore[arg-type]
        cache_hit=bool(cache_values) and all(cache_values),
        engine_capabilities=engine_capabilities,
        graph=(graph.metadata if (transitive_ran and graph is not None) else None),
    )

    result = VerifyDependenciesResult(
        verdict=verdict,
        summary=_summary(verdict, len(blocked_packages), len(risky_packages)),
        blocked_packages=blocked_packages,
        risky_packages=risky_packages,
        safer_versions=safer_versions,
        safer_alternatives=safer_alternatives,
        reasons=list(dict.fromkeys(reasons))[:32],
        metadata=metadata,
    )
    result._source_failures = source_failures
    codes = _reason_codes(blocked_packages + risky_packages)
    _logger.info(
        "mcp_security.verify_dependencies.exit source=%s org_id=%s verdict=%s blocked_count=%s risky_count=%s latency_ms=%s reason_codes=%s data_source_failures=%s",
        source,
        org_id,
        verdict,
        len(blocked_packages),
        len(risky_packages),
        latency_ms,
        ",".join(codes),
        json.dumps(source_failures, sort_keys=True),
    )
    if not verify_only:
        emit_metric("sca_verify_dependencies_verdicts_total", labels={"source": source, "verdict": verdict})
        emit_metric("sca_verify_dependencies_latency_ms_avg", latency_ms, labels={"source": source})
    return result


def _relationship_for_request(
    *,
    graph: "DependencyGraph | None",
    name: str,
    version: str | None,
) -> Literal["direct", "transitive", "unknown"]:
    if graph is None:
        return "unknown"
    from services.sca.transitive import relationship_for

    return relationship_for(graph=graph, name=name, version=version)


def _paths_for_request(
    *,
    graph: "DependencyGraph | None",
    name: str,
    version: str | None,
) -> list[DependencyPath]:
    if graph is None:
        return []
    from services.sca.transitive import find_dependency_paths

    return find_dependency_paths(graph=graph, target_name=name, target_version=version)
