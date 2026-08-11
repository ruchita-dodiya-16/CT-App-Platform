#!/usr/bin/env python3
"""Seed Neo4j Brain with PR-analysis context for jash-CT/m3.1 and jash-CT/m2.1.

Populates all 8 query buckets used by BrainContextFetcher:
  1. Threats in touched files       (ThreatAtom -[:DETECTED_IN]-> CodeAtom)
  2. Dependency CVEs                (DependencyAtom -[:INTRODUCES_RISK]-> ExternalIntelAtom)
  3. Architecture rule violations   (CodeAtom -[:VIOLATES_RULE]-> ArchitectureRuleAtom)
  4. Trust boundaries               (TrustBoundaryAtom)
  5. Open governance items          (GovernanceTraceAtom -[:DETECTED_IN]-> CodeAtom)
  6. Developer notes in code        (DiscussionAtom -[:DETECTED_IN]-> CodeAtom)
  7. Security policies              (PolicyAtom -[:APPLIES_TO]-> CodeAtom)
  8. Prior changes on same files    (ChangeAtom -[:INCLUDES_CODE]-> CodeAtom)

CodeAtom.name is set to the repo-relative file path (matches PR diff paths).

Usage::

    python backend/brain/scripts/seed_pr_analysis_brain.py \\
        --org-id 1 \\
        --neo4j-uri bolt://localhost:7687 \\
        --neo4j-pass brain-neo4j-please-change
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone

try:
    from neo4j import GraphDatabase
except ImportError:
    print("neo4j driver not installed. Run: pip install 'neo4j>=5.0'", file=sys.stderr)
    raise

_LOG = logging.getLogger("seed_pr_analysis_brain")
_NOW = datetime.now(timezone.utc).isoformat()
_SEED_PREFIX = "seed_prctx_"

# ---------------------------------------------------------------------------
# Repo definitions
# ---------------------------------------------------------------------------

M31_REPO = "jash-CT/m3.1"
M21_REPO = "jash-CT/m2.1"

M31_FILES = [
    "src/payments/service.ts",
    "src/payments/routes.ts",
    "src/cards/service.ts",
    "src/gateways/service.ts",
    "src/gateways/routes.ts",
    "src/shared/middleware.ts",
    "src/shared/database.ts",
    "src/kyc/service.ts",
    "package.json",
]

M21_FILES = [
    "src/api/routes/patients.ts",
    "src/api/routes/auth.ts",
    "src/api/routes/referrals.ts",
    "src/api/middleware/auth.ts",
    "src/infrastructure/encryption/crypto.ts",
    "src/infrastructure/database/client.ts",
    "package.json",
]


def _code_id(org_id: int, repo: str, path: str) -> str:
    return f"code_{org_id}_{repo.replace('/', '_')}_{path.replace('/', '_')}"


def _cleanup(session, org_id: int) -> None:
    session.run(
        """
        MATCH (n {org_id: $org_id})
        WHERE n.id STARTS WITH $prefix
        DETACH DELETE n
        """,
        org_id=org_id,
        prefix=_SEED_PREFIX,
    )


def _merge_atom(session, atom: dict) -> None:
    atom_type = atom["type"]
    parts = atom_type.split("_")
    label = "".join(p.capitalize() for p in parts)
    if not label.endswith("Atom"):
        label += "Atom"

    payload = atom.get("payload", {})
    payload_json = json.dumps(payload, default=str)
    pl = payload

    session.run(
        f"""
        MERGE (n:Atom:{label} {{id: $id, org_id: $org_id}})
        SET n.type = $type,
            n.schema_version = 'atom.v1',
            n.event_time = datetime($now),
            n.ingest_time = datetime($now),
            n.valid_from = datetime($now),
            n.source_system = $source_system,
            n.detection_method = $detection_method,
            n.confidence = $confidence,
            n.evidence = $evidence,
            n.change_id = $change_id,
            n.change_id_confidence = $change_id_confidence,
            n.summary = $summary,
            n.title = $title,
            n.payload = $payload,
            n.status = $status,
            n.severity = $severity,
            n.repo = $repo,
            n.path = $path,
            n.name = $name,
            n.version = $version,
            n.ecosystem = $ecosystem
        """,
        id=atom["id"],
        org_id=atom["org_id"],
        type=atom_type,
        now=_NOW,
        source_system=atom.get("source_system", "seed_pr_analysis_brain"),
        detection_method=atom.get("detection_method", "deterministic"),
        confidence=atom.get("confidence", 1.0),
        evidence=atom.get("evidence", ""),
        change_id=atom.get("change_id", ""),
        change_id_confidence=atom.get("change_id_confidence", 0.0),
        summary=pl.get("summary") or pl.get("title") or "",
        title=pl.get("title", ""),
        payload=payload_json,
        status=pl.get("status", ""),
        severity=pl.get("severity", ""),
        repo=pl.get("repo", atom.get("repo", "")),
        path=pl.get("path", atom.get("path", "")),
        name=atom.get("name", pl.get("name", pl.get("path", ""))),
        version=pl.get("version", ""),
        ecosystem=pl.get("ecosystem", ""),
    )


def _edge(session, cypher: str, **params) -> None:
    session.run(cypher, **params)


def _seed_code_atoms(session, org_id: int, repo: str, files: list[str]) -> None:
    for path in files:
        _merge_atom(
            session,
            {
                "id": f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
                "org_id": org_id,
                "type": "code",
                "name": path,
                "path": path,
                "repo": repo,
                "payload": {
                    "repo": repo,
                    "path": path,
                    "name": path,
                    "language": "typescript" if path.endswith(".ts") else "json",
                    "summary": f"Baseline file {path} in {repo}",
                },
            },
        )


def _seed_m31(session, org_id: int) -> None:
    repo = M31_REPO

    # --- 8. Prior changes ---
    for chg_id, pr_num, title, files, findings in [
        (
            f"{_SEED_PREFIX}chg_m31_pr1",
            1,
            "feat: payment orchestration with idempotency",
            ["src/payments/service.ts", "src/payments/routes.ts"],
            "Idempotency race on concurrent POST /api/payments — accepted-risk pending Redis lock",
        ),
        (
            f"{_SEED_PREFIX}chg_m31_pr2",
            2,
            "feat: card issuing and PIN management",
            ["src/cards/service.ts"],
            "Weak PIN hash (SHA-256) flagged; remediation deferred to key-management sprint",
        ),
    ]:
        _merge_atom(
            session,
            {
                "id": chg_id,
                "org_id": org_id,
                "type": "change",
                "change_id": chg_id,
                "change_id_confidence": 1.0,
                "evidence": title,
                "payload": {
                    "title": title,
                    "repo": repo,
                    "pr_number": pr_num,
                    "pr_url": f"https://github.com/{repo}/pull/{pr_num}",
                    "status": "merged",
                    "summary": findings,
                    "files": files,
                },
            },
        )
        for f in files:
            _edge(
                session,
                """
                MATCH (ch:ChangeAtom {id: $chg_id, org_id: $org_id})
                MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
                MERGE (ch)-[:INCLUDES_CODE]->(c)
                """,
                chg_id=chg_id,
                org_id=org_id,
                code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, f)}",
            )

    # --- 1. Threats ---
    threats = [
        (
            f"{_SEED_PREFIX}threat_m31_pin_hash",
            "src/cards/service.ts",
            "Weak PIN hashing (SHA-256)",
            "critical",
            "CWE-916",
            "setCardPIN uses crypto.createHash('sha256') — not a password-grade KDF; offline brute-force feasible",
        ),
        (
            f"{_SEED_PREFIX}threat_m31_cbc_encryption",
            "src/cards/service.ts",
            "Card data encrypted with AES-256-CBC (no integrity)",
            "high",
            "CWE-327",
            "encryptCardData uses AES-256-CBC without authentication tag — malleability risk on stored PAN/CVV",
        ),
        (
            f"{_SEED_PREFIX}threat_m31_query_logging",
            "src/shared/database.ts",
            "SQL query text logged at debug level",
            "medium",
            "CWE-532",
            "query() logs full SQL text — may leak PII/payment identifiers when debug logging enabled",
        ),
        (
            f"{_SEED_PREFIX}threat_m31_idor_payment",
            "src/payments/service.ts",
            "getPayment lacks user ownership check",
            "high",
            "CWE-639",
            "getPayment(paymentId) returns row without verifying caller owns user_id — IDOR if route omits check",
        ),
    ]
    for tid, path, title, severity, cwe, evidence in threats:
        _merge_atom(
            session,
            {
                "id": tid,
                "org_id": org_id,
                "type": "threat",
                "detection_method": "pattern",
                "confidence": 0.85,
                "evidence": evidence,
                "payload": {
                    "title": title,
                    "severity": severity,
                    "cwe_id": cwe,
                    "affected_repo": repo,
                    "affected_path": path,
                    "summary": evidence,
                },
            },
        )
        _edge(
            session,
            """
            MATCH (t:ThreatAtom {id: $tid, org_id: $org_id})
            MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
            MERGE (t)-[:DETECTED_IN]->(c)
            """,
            tid=tid,
            org_id=org_id,
            code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
        )

    # --- 2. Dependency CVEs ---
    deps = [
        (
            f"{_SEED_PREFIX}dep_m31_express",
            "express",
            "4.18.2",
            "npm",
            f"{_SEED_PREFIX}intel_m31_cve_express",
            "CVE-2024-43799",
            7.5,
            0.12,
            True,
            "Express response body manipulation when using response.redirect() — active exploit in wild per CISA KEV",
        ),
        (
            f"{_SEED_PREFIX}dep_m31_awssdk",
            "aws-sdk",
            "2.1505.0",
            "npm",
            f"{_SEED_PREFIX}intel_m31_cve_awssdk",
            "CVE-2023-45809",
            8.1,
            0.45,
            False,
            "AWS SDK v2 end-of-life; multiple credential-handling advisories — prioritize migration to v3",
        ),
    ]
    for dep_id, name, version, eco, intel_id, cve, cvss, epss, is_kev, summary in deps:
        _merge_atom(
            session,
            {
                "id": dep_id,
                "org_id": org_id,
                "type": "dependency",
                "name": name,
                "payload": {
                    "name": name,
                    "version": version,
                    "ecosystem": eco,
                    "repo": repo,
                    "path": "package.json",
                },
            },
        )
        _merge_atom(
            session,
            {
                "id": intel_id,
                "org_id": org_id,
                "type": "external_intel",
                "severity": "high" if cvss >= 7 else "medium",
                "payload": {
                    "cve_id": cve,
                    "cvss_score": cvss,
                    "epss_score": epss,
                    "is_kev": is_kev,
                    "affected_packages": [name],
                    "summary": summary,
                },
            },
        )
        _edge(
            session,
            """
            MATCH (d:DependencyAtom {id: $dep_id, org_id: $org_id})
            MATCH (e:ExternalIntelAtom {id: $intel_id, org_id: $org_id})
            MERGE (d)-[:INTRODUCES_RISK]->(e)
            """,
            dep_id=dep_id,
            org_id=org_id,
            intel_id=intel_id,
        )

    # --- 3. Architecture rules (with violations on baseline files) ---
    rules = [
        (
            f"{_SEED_PREFIX}rule_m31_no_raw_sql_api",
            "No raw SQL from API route handlers",
            "FIN-ARCH-001",
            "API route files must delegate to service layer; inline SQL in routes is prohibited",
        ),
        (
            f"{_SEED_PREFIX}rule_m31_card_crypto",
            "Card data must use AES-256-GCM with dedicated key",
            "PCI-ARCH-003",
            "PAN/CVV encryption must use authenticated encryption and a key distinct from auth secrets",
        ),
        (
            f"{_SEED_PREFIX}rule_m31_inmemory_ratelimit",
            "Rate limiting must be Redis-backed in production",
            "FIN-ARCH-007",
            "In-memory rate limiters do not survive horizontal scaling — use shared store",
        ),
    ]
    violations = [
        ("src/shared/middleware.ts", f"{_SEED_PREFIX}rule_m31_inmemory_ratelimit"),
        ("src/cards/service.ts", f"{_SEED_PREFIX}rule_m31_card_crypto"),
    ]
    for rid, title, rule_id, summary in rules:
        _merge_atom(
            session,
            {
                "id": rid,
                "org_id": org_id,
                "type": "architecture_rule",
                "payload": {
                    "title": title,
                    "rule_id": rule_id,
                    "summary": summary,
                    "enforcement": "block",
                },
            },
        )
    for path, rid in violations:
        _edge(
            session,
            """
            MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
            MATCH (r:ArchitectureRuleAtom {id: $rid, org_id: $org_id})
            MERGE (c)-[:VIOLATES_RULE]->(r)
            """,
            code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
            org_id=org_id,
            rid=rid,
        )

    # --- 4. Trust boundaries ---
    boundaries = [
        (
            f"{_SEED_PREFIX}tb_m31_public_to_db",
            "Public Internet → Express API → PostgreSQL",
            "PCI-scoped payment and card data crosses from untrusted internet into the primary datastore",
            ["src/payments/routes.ts", "src/cards/service.ts"],
        ),
        (
            f"{_SEED_PREFIX}tb_m31_partner_gateway",
            "Partner webhook ingress → internal services",
            "Untrusted partner callbacks enter via gateways/webhooks — HMAC required before any state change",
            ["src/gateways/routes.ts", "src/gateways/service.ts"],
        ),
    ]
    for tb_id, title, summary, paths in boundaries:
        _merge_atom(
            session,
            {
                "id": tb_id,
                "org_id": org_id,
                "type": "trust_boundary",
                "payload": {
                    "title": title,
                    "summary": summary,
                    "risk_level": "high",
                    "affected_paths": paths,
                    "repo": repo,
                },
            },
        )

    # --- 5. Open governance items ---
    gov_items = [
        (
            f"{_SEED_PREFIX}gov_m31_partner_key",
            "src/gateways/service.ts",
            "OPEN: Hardcoded partner webhook secret in .env.example never rotated",
            "Partner webhook HMAC secret was committed in PR #1 example env — production rotation still pending",
            "open",
        ),
        (
            f"{_SEED_PREFIX}gov_m31_key_reuse",
            "src/cards/service.ts",
            "OPEN: Card encryption key derived from auth secret",
            "getEncryptionKey() reuses config.auth.secretKey — violates key-separation policy from security review",
            "open",
        ),
    ]
    for gid, path, title, summary, status in gov_items:
        _merge_atom(
            session,
            {
                "id": gid,
                "org_id": org_id,
                "type": "governance_trace",
                "payload": {
                    "title": title,
                    "summary": summary,
                    "status": status,
                    "repo": repo,
                    "path": path,
                },
            },
        )
        _edge(
            session,
            """
            MATCH (g:GovernanceTraceAtom {id: $gid, org_id: $org_id})
            MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
            MERGE (g)-[:DETECTED_IN]->(c)
            """,
            gid=gid,
            org_id=org_id,
            code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
        )

    # --- 6. Developer notes (discussions) ---
    discussions = [
        (
            f"{_SEED_PREFIX}disc_m31_idor",
            "src/payments/service.ts",
            "IDOR risk here — getPayment does not check userId",
            "Developer left explicit IDOR warning; must verify routes enforce ownership before merge",
        ),
        (
            f"{_SEED_PREFIX}disc_m31_ratelimit",
            "src/shared/middleware.ts",
            "TODO: in-memory rate limit breaks with multiple pods",
            "Inline note: rateLimitMiddleware uses Map — not safe for k8s replica > 1",
        ),
    ]
    for did, path, title, body in discussions:
        _merge_atom(
            session,
            {
                "id": did,
                "org_id": org_id,
                "type": "discussion",
                "payload": {
                    "title": title,
                    "body": body,
                    "kind": "inline_comment",
                    "repo": repo,
                    "path": path,
                },
            },
        )
        _edge(
            session,
            """
            MATCH (d:DiscussionAtom {id: $did, org_id: $org_id})
            MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
            MERGE (d)-[:DETECTED_IN]->(c)
            """,
            did=did,
            org_id=org_id,
            code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
        )

    # --- 7. Security policies ---
    policies = [
        (
            f"{_SEED_PREFIX}policy_m31_pci_pan",
            "PCI-DSS 3.4: Render PAN unreadable anywhere it is stored",
            "POL-PCI-034",
            ["src/cards/service.ts", "src/payments/service.ts"],
        ),
        (
            f"{_SEED_PREFIX}policy_m31_idempotency",
            "All POST /api/payments must require Idempotency-Key header",
            "POL-FIN-IDEM",
            ["src/payments/routes.ts", "src/payments/service.ts"],
        ),
        (
            f"{_SEED_PREFIX}policy_m31_owasp_a07",
            "OWASP-A07: No auth tokens in browser localStorage",
            "OWASP-A07",
            ["src/shared/middleware.ts"],
        ),
    ]
    for pid, title, policy_id, paths in policies:
        _merge_atom(
            session,
            {
                "id": pid,
                "org_id": org_id,
                "type": "policy",
                "payload": {
                    "title": title,
                    "policy_id": policy_id,
                    "severity": "critical",
                    "enforcement": "block",
                    "scope": "fintech-backend",
                },
            },
        )
        for path in paths:
            _edge(
                session,
                """
                MATCH (p:PolicyAtom {id: $pid, org_id: $org_id})
                MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
                MERGE (p)-[:APPLIES_TO]->(c)
                """,
                pid=pid,
                org_id=org_id,
                code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
            )


def _seed_m21(session, org_id: int) -> None:
    repo = M21_REPO

    # --- 8. Prior changes ---
    for chg_id, pr_num, title, files, findings in [
        (
            f"{_SEED_PREFIX}chg_m21_pr1",
            1,
            "feat: patient intake and PHI encryption",
            ["src/api/routes/patients.ts", "src/infrastructure/encryption/crypto.ts"],
            "IDOR on GET /patients/:id flagged in review — fix deferred",
        ),
    ]:
        _merge_atom(
            session,
            {
                "id": chg_id,
                "org_id": org_id,
                "type": "change",
                "change_id": chg_id,
                "change_id_confidence": 1.0,
                "evidence": title,
                "payload": {
                    "title": title,
                    "repo": repo,
                    "pr_number": pr_num,
                    "pr_url": f"https://github.com/{repo}/pull/{pr_num}",
                    "status": "merged",
                    "summary": findings,
                    "files": files,
                },
            },
        )
        for f in files:
            _edge(
                session,
                """
                MATCH (ch:ChangeAtom {id: $chg_id, org_id: $org_id})
                MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
                MERGE (ch)-[:INCLUDES_CODE]->(c)
                """,
                chg_id=chg_id,
                org_id=org_id,
                code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, f)}",
            )

    # --- 1. Threats ---
    threats = [
        (
            f"{_SEED_PREFIX}threat_m21_idor_patient",
            "src/api/routes/patients.ts",
            "IDOR: patient record readable without authorization check",
            "critical",
            "CWE-639",
            "GET /:id returns decrypted PHI for any UUID — no check that req.user may access this patient",
        ),
        (
            f"{_SEED_PREFIX}threat_m21_consent_idor",
            "src/api/routes/patients.ts",
            "IDOR: consent creation on arbitrary patient_id",
            "high",
            "CWE-639",
            "POST /:id/consents does not verify caller is authorized for patient — horizontal privilege escalation",
        ),
        (
            f"{_SEED_PREFIX}threat_m21_sql_in_routes",
            "src/api/routes/patients.ts",
            "SQL in route handlers violates layered architecture",
            "medium",
            "CWE-1061",
            "Parameterized SQL embedded directly in route file — bypasses domain/service layer mandated by ARCH-HC-001",
        ),
    ]
    for tid, path, title, severity, cwe, evidence in threats:
        _merge_atom(
            session,
            {
                "id": tid,
                "org_id": org_id,
                "type": "threat",
                "detection_method": "pattern",
                "confidence": 0.9,
                "evidence": evidence,
                "payload": {
                    "title": title,
                    "severity": severity,
                    "cwe_id": cwe,
                    "affected_repo": repo,
                    "affected_path": path,
                    "summary": evidence,
                },
            },
        )
        _edge(
            session,
            """
            MATCH (t:ThreatAtom {id: $tid, org_id: $org_id})
            MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
            MERGE (t)-[:DETECTED_IN]->(c)
            """,
            tid=tid,
            org_id=org_id,
            code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
        )

    # --- 2. Dependency CVEs ---
    deps = [
        (
            f"{_SEED_PREFIX}dep_m21_jsonwebtoken",
            "jsonwebtoken",
            "9.0.2",
            "npm",
            f"{_SEED_PREFIX}intel_m21_cve_jwt",
            "CVE-2024-55565",
            7.2,
            0.38,
            False,
            "jsonwebtoken algorithm confusion when algorithms array not strictly enforced — verify HS256-only config",
        ),
        (
            f"{_SEED_PREFIX}dep_m21_express",
            "express",
            "4.18.2",
            "npm",
            f"{_SEED_PREFIX}intel_m21_cve_express",
            "CVE-2024-43799",
            7.5,
            0.12,
            True,
            "Express open redirect / response manipulation — prioritize patch to >=4.21.0",
        ),
    ]
    for dep_id, name, version, eco, intel_id, cve, cvss, epss, is_kev, summary in deps:
        _merge_atom(
            session,
            {
                "id": dep_id,
                "org_id": org_id,
                "type": "dependency",
                "name": name,
                "payload": {
                    "name": name,
                    "version": version,
                    "ecosystem": eco,
                    "repo": repo,
                    "path": "package.json",
                },
            },
        )
        _merge_atom(
            session,
            {
                "id": intel_id,
                "org_id": org_id,
                "type": "external_intel",
                "severity": "high",
                "payload": {
                    "cve_id": cve,
                    "cvss_score": cvss,
                    "epss_score": epss,
                    "is_kev": is_kev,
                    "affected_packages": [name],
                    "summary": summary,
                },
            },
        )
        _edge(
            session,
            """
            MATCH (d:DependencyAtom {id: $dep_id, org_id: $org_id})
            MATCH (e:ExternalIntelAtom {id: $intel_id, org_id: $org_id})
            MERGE (d)-[:INTRODUCES_RISK]->(e)
            """,
            dep_id=dep_id,
            org_id=org_id,
            intel_id=intel_id,
        )

    # --- 3. Architecture rules ---
    rules = [
        (
            f"{_SEED_PREFIX}rule_m21_layered_sql",
            "No SQL in API route layer",
            "ARCH-HC-001",
            "Route handlers must call service/domain layer — SQL only in persistence layer",
        ),
        (
            f"{_SEED_PREFIX}rule_m21_phi_access",
            "PHI access requires authorization invariant",
            "HIPAA-ARCH-002",
            "Every PHI read/write must verify requesting user is authorized for that patient record",
        ),
    ]
    violations = [
        ("src/api/routes/patients.ts", f"{_SEED_PREFIX}rule_m21_layered_sql"),
        ("src/api/routes/patients.ts", f"{_SEED_PREFIX}rule_m21_phi_access"),
    ]
    for rid, title, rule_id, summary in rules:
        _merge_atom(
            session,
            {
                "id": rid,
                "org_id": org_id,
                "type": "architecture_rule",
                "payload": {
                    "title": title,
                    "rule_id": rule_id,
                    "summary": summary,
                    "enforcement": "block",
                },
            },
        )
    for path, rid in violations:
        _edge(
            session,
            """
            MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
            MATCH (r:ArchitectureRuleAtom {id: $rid, org_id: $org_id})
            MERGE (c)-[:VIOLATES_RULE]->(r)
            """,
            code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
            org_id=org_id,
            rid=rid,
        )

    # --- 4. Trust boundaries ---
    boundaries = [
        (
            f"{_SEED_PREFIX}tb_m21_public_phi",
            "Public Internet → Healthcare API → PostgreSQL (PHI)",
            "All patient demographics and clinical data cross from internet into encrypted Postgres — HIPAA scope",
            ["src/api/routes/patients.ts"],
        ),
        (
            f"{_SEED_PREFIX}tb_m21_ehr_fhir",
            "Internal API → External EHR/FHIR systems",
            "Bidirectional FHIR sync crosses organizational trust boundary — credentials and scope critical",
            ["src/api/routes/referrals.ts"],
        ),
    ]
    for tb_id, title, summary, paths in boundaries:
        _merge_atom(
            session,
            {
                "id": tb_id,
                "org_id": org_id,
                "type": "trust_boundary",
                "payload": {
                    "title": title,
                    "summary": summary,
                    "risk_level": "critical",
                    "affected_paths": paths,
                    "repo": repo,
                },
            },
        )

    # --- 5. Open governance ---
    gov_items = [
        (
            f"{_SEED_PREFIX}gov_m21_idor_unfixed",
            "src/api/routes/patients.ts",
            "OPEN: IDOR on patient GET never remediated after PR #1",
            "Security review from PR #1 accepted-risk with 30-day SLA — SLA expired, still unfixed",
            "open",
        ),
        (
            f"{_SEED_PREFIX}gov_m21_list_no_filter",
            "src/api/routes/patients.ts",
            "OPEN: Patient list returns all records without provider scoping",
            "GET / returns global patient list — providers should only see assigned patients per policy",
            "open",
        ),
    ]
    for gid, path, title, summary, status in gov_items:
        _merge_atom(
            session,
            {
                "id": gid,
                "org_id": org_id,
                "type": "governance_trace",
                "payload": {
                    "title": title,
                    "summary": summary,
                    "status": status,
                    "repo": repo,
                    "path": path,
                },
            },
        )
        _edge(
            session,
            """
            MATCH (g:GovernanceTraceAtom {id: $gid, org_id: $org_id})
            MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
            MERGE (g)-[:DETECTED_IN]->(c)
            """,
            gid=gid,
            org_id=org_id,
            code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
        )

    # --- 6. Developer notes ---
    discussions = [
        (
            f"{_SEED_PREFIX}disc_m21_idor",
            "src/api/routes/patients.ts",
            "IDOR risk here — any authenticated user can read any patient",
            "Explicit developer warning in code review thread promoted to graph",
        ),
        (
            f"{_SEED_PREFIX}disc_m21_audit",
            "src/api/routes/patients.ts",
            "FIXME: add break-glass access logging for emergency PHI reads",
            "Developer note: emergency override path not yet implemented",
        ),
    ]
    for did, path, title, body in discussions:
        _merge_atom(
            session,
            {
                "id": did,
                "org_id": org_id,
                "type": "discussion",
                "payload": {
                    "title": title,
                    "body": body,
                    "kind": "inline_comment",
                    "repo": repo,
                    "path": path,
                },
            },
        )
        _edge(
            session,
            """
            MATCH (d:DiscussionAtom {id: $did, org_id: $org_id})
            MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
            MERGE (d)-[:DETECTED_IN]->(c)
            """,
            did=did,
            org_id=org_id,
            code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
        )

    # --- 7. Security policies ---
    policies = [
        (
            f"{_SEED_PREFIX}policy_m21_hipaa_access",
            "HIPAA §164.312(a)(1): Access control on PHI",
            "HIPAA-164-312",
            ["src/api/routes/patients.ts"],
        ),
        (
            f"{_SEED_PREFIX}policy_m21_owasp_a01",
            "OWASP-A01: Broken access control — mandatory on all PHI endpoints",
            "OWASP-A01",
            ["src/api/routes/patients.ts", "src/api/routes/referrals.ts"],
        ),
        (
            f"{_SEED_PREFIX}policy_m21_jwt_hs256",
            "JWT must enforce HS256 algorithm only",
            "POL-HC-JWT",
            ["src/api/middleware/auth.ts"],
        ),
    ]
    for pid, title, policy_id, paths in policies:
        _merge_atom(
            session,
            {
                "id": pid,
                "org_id": org_id,
                "type": "policy",
                "payload": {
                    "title": title,
                    "policy_id": policy_id,
                    "severity": "critical",
                    "enforcement": "block",
                    "scope": "healthcare-coordination",
                },
            },
        )
        for path in paths:
            _edge(
                session,
                """
                MATCH (p:PolicyAtom {id: $pid, org_id: $org_id})
                MATCH (c:CodeAtom {id: $code_id, org_id: $org_id})
                MERGE (p)-[:APPLIES_TO]->(c)
                """,
                pid=pid,
                org_id=org_id,
                code_id=f"{_SEED_PREFIX}{_code_id(org_id, repo, path)}",
            )


def _verify(session, org_id: int) -> dict[str, int]:
    rows = session.run(
        """
        MATCH (n {org_id: $org_id})
        WHERE n.id STARTS WITH $prefix
        RETURN labels(n)[1] AS label, count(*) AS cnt
        ORDER BY label
        """,
        org_id=org_id,
        prefix=_SEED_PREFIX,
    )
    return {r["label"]: r["cnt"] for r in rows}


def _run(args: argparse.Namespace) -> int:
    driver = GraphDatabase.driver(args.neo4j_uri, auth=(args.neo4j_user, args.neo4j_pass))
    try:
        with driver.session() as session:
            _LOG.info("Cleaning prior seed atoms (prefix=%s)", _SEED_PREFIX)
            _cleanup(session, args.org_id)

            _LOG.info("Seeding CodeAtoms for %s", M31_REPO)
            _seed_code_atoms(session, args.org_id, M31_REPO, M31_FILES)
            _LOG.info("Seeding PR context for %s", M31_REPO)
            _seed_m31(session, args.org_id)

            _LOG.info("Seeding CodeAtoms for %s", M21_REPO)
            _seed_code_atoms(session, args.org_id, M21_REPO, M21_FILES)
            _LOG.info("Seeding PR context for %s", M21_REPO)
            _seed_m21(session, args.org_id)

            counts = _verify(session, args.org_id)
            _LOG.info("Seeded atom counts by label: %s", counts)

            # Spot-check: threats for a known file
            sample = session.run(
                """
                MATCH (t:ThreatAtom {org_id: $org_id})-[:DETECTED_IN]->(c:CodeAtom {org_id: $org_id})
                WHERE c.name = 'src/cards/service.ts'
                RETURN t.title AS threat, c.name AS file
                """,
                org_id=args.org_id,
            ).data()
            _LOG.info("Sample threat query (src/cards/service.ts): %s", sample)
    finally:
        driver.close()

    print(f"\n[DONE] PR analysis brain context seeded for {M31_REPO} and {M21_REPO} (org_id={args.org_id})")
    return 0


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    p.add_argument("--org-id", type=int, default=int(os.environ.get("ORG_ID", "1")))
    p.add_argument("--neo4j-uri", default=os.environ.get("NEO4J_URI", "bolt://localhost:7687"))
    p.add_argument("--neo4j-user", default=os.environ.get("NEO4J_USER", "neo4j"))
    p.add_argument(
        "--neo4j-pass",
        default=os.environ.get("NEO4J_PASSWORD", "brain-neo4j-please-change"),
    )
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raise SystemExit(_run(_parse_args()))
