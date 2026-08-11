from services.sca.models import (
    DependencyPath,
    DependencyPathNode,
    ExploitabilitySignal,
    PackageFinding,
    ResultMetadata,
    SaferVersion,
    StaticReachabilityEvidence,
    StaticReachabilityHint,
    VerifyDependenciesResult,
)
from services.sca.project_analysis import (
    build_project_analysis_sca_findings,
    build_sca_persistence_payload,
    merge_sca_persistence_payloads,
)


def _blocked_result() -> VerifyDependenciesResult:
    return VerifyDependenciesResult(
        verdict="block",
        summary="lodash is vulnerable",
        blocked_packages=[
            PackageFinding(
                ecosystem="npm",
                name="lodash",
                resolved_version="4.17.21",
                severity="critical",
                reason_codes=["known_vulnerability"],
                confidence="high",
                reason="Known exploitable vulnerability in lodash.",
                source_file="package.json",
                dependency_paths=[
                    DependencyPath(
                        nodes=[
                            DependencyPathNode(ecosystem="npm", name="app"),
                            DependencyPathNode(ecosystem="npm", name="lodash", version="4.17.21"),
                        ]
                    )
                ],
                exploitability=ExploitabilitySignal(
                    level="known_exploited",
                    explanation="KEV-listed vulnerability with active exploitation.",
                ),
                static_reachability=StaticReachabilityHint(
                    label="likely_used",
                    confidence="high",
                    evidence=[
                        StaticReachabilityEvidence(
                            kind="import",
                            file="src/app.js",
                            line=12,
                            excerpt="import _ from 'lodash'",
                        )
                    ],
                    explanation="lodash is imported in runtime code.",
                ),
            )
        ],
        risky_packages=[],
        safer_versions=[
            SaferVersion(
                ecosystem="npm",
                name="lodash",
                current_specifier="4.17.21",
                recommended_specifier="4.17.22",
                reason="First non-vulnerable release.",
            )
        ],
        safer_alternatives=[],
        reasons=["known_vulnerability"],
        metadata=ResultMetadata(checked_at="2026-05-07T00:00:00Z", data_sources=["osv"]),
    )


def test_build_project_analysis_sca_findings_preserves_sca_metadata():
    payload = build_sca_persistence_payload(
        _blocked_result(),
        project_id=7,
        source="baseline",
        run_id=12,
        repo_full_name="acme/lib",
    )

    findings = build_project_analysis_sca_findings(payload)

    assert len(findings) == 1
    finding = findings[0]
    assert finding["type"] == "SCA"
    assert finding["category"] == "SCA"
    assert finding["title"] == "SCA: npm:lodash"
    assert finding["fix"] == "Upgrade to 4.17.22."
    assert finding["sca_details"]["package"]["name"] == "lodash"
    assert finding["sca_details"]["exploitability"]["level"] == "known_exploited"
    assert finding["sca_details"]["static_reachability"]["label"] == "likely_used"
    assert finding["sca_details"]["scan_context"]["run_id"] == 12
    assert finding["locations"][0]["file"].startswith("acme_lib/codebase/")


def test_build_project_analysis_sca_findings_marks_pr_mitigations():
    baseline_payload = build_sca_persistence_payload(
        _blocked_result(),
        project_id=7,
        source="baseline",
        run_id=12,
    )
    current_payload = build_sca_persistence_payload(
        VerifyDependenciesResult(
            verdict="allow",
            summary="safe",
            blocked_packages=[],
            risky_packages=[],
            safer_versions=[],
            safer_alternatives=[],
            reasons=[],
            metadata=ResultMetadata(checked_at="2026-05-07T01:00:00Z", data_sources=["osv"]),
        ),
        project_id=7,
        source="pr",
        pr_number=44,
        changed_package_keys=["npm:lodash"],
    )

    findings = build_project_analysis_sca_findings(
        current_payload,
        baseline_payload=baseline_payload,
    )

    assert len(findings) == 1
    assert findings[0]["title"] == "SCA: npm:lodash"
    assert findings[0]["pr_status"] == "mitigated"


def test_merge_sca_persistence_payloads_replaces_changed_dependency_state():
    baseline_payload = build_sca_persistence_payload(
        _blocked_result(),
        project_id=7,
        source="baseline",
        run_id=12,
    )
    current_payload = build_sca_persistence_payload(
        VerifyDependenciesResult(
            verdict="allow",
            summary="safe",
            blocked_packages=[],
            risky_packages=[],
            safer_versions=[],
            safer_alternatives=[],
            reasons=[],
            metadata=ResultMetadata(checked_at="2026-05-07T01:00:00Z", data_sources=["osv"]),
        ),
        project_id=7,
        source="pr",
        pr_number=44,
        changed_package_keys=["npm:lodash"],
    )

    merged = merge_sca_persistence_payloads(baseline_payload, current_payload)

    assert merged["context"]["source"] == "baseline"
    assert merged["result"]["verdict"] == "allow"
    assert merged["result"]["blocked_packages"] == []
    assert merged["result"]["risky_packages"] == []
