#!/usr/bin/env python3
"""Seed Neo4j with atoms for PR #3 (clean) and PR #4 (risky).

Bypasses the Redpanda extractors and writes atoms directly to Neo4j,
matching the exact schema the extractors would produce.
"""

import json
import subprocess
from datetime import datetime, timezone

_NOW = datetime.now(timezone.utc).isoformat()

# Change IDs for our two PRs
CHG_ID_CLEAN = "chg_test_pr3_clean"
CHG_ID_RISKY = "chg_test_pr4_risky"

PR3_CLEAN_CONTENT = '''"""
User service with secure coding practices.
"""
import os
import hashlib
import secrets
from datetime import datetime, timezone


def get_db_connection():
    host = os.environ.get("DB_HOST", "localhost")
    user = os.environ.get("DB_USER")
    password = os.environ.get("DB_PASSWORD")
    return {"host": host, "user": user, "password": password}


def hash_password(password: str, salt: bytes = None) -> tuple[str, bytes]:
    if salt is None:
        salt = secrets.token_bytes(32)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100000)
    return key.hex(), salt


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def get_user(conn, user_id: int) -> dict:
    cursor = conn.cursor()
    cursor.execute("SELECT id, username, email FROM users WHERE id = %s", (user_id,))
    return cursor.fetchone()


def create_user(conn, username: str, email: str, password: str) -> dict:
    pw_hash, salt = hash_password(password)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO users (username, email, password_hash, salt, created_at) VALUES (%s, %s, %s, %s, %s)",
        (username, email, pw_hash, salt.hex(), datetime.now(timezone.utc)),
    )
    conn.commit()
    return {"username": username, "status": "created"}
'''

PR4_RISKY_CONTENT = '''"""
Payment processing service.
"""
import os
import pickle
import subprocess
import hashlib

STRIPE_API_KEY = "sk_test_HARDCODED_KEY_DO_NOT_USE_IN_PRODUCTION_1234567890"
DB_PASSWORD = "production_db_p@ss!"

def process_refund(user_input):
    data = pickle.loads(user_input)
    return data

def run_report(report_name):
    result = subprocess.Popen(f"generate_report {report_name}", shell=True)
    return result

def verify_payment(amount):
    checksum = hashlib.md5(str(amount).encode()).hexdigest()
    return checksum

def get_transaction(conn, tx_id):
    query = f"SELECT * FROM transactions WHERE id = \\'{tx_id}\\'"
    cursor = conn.cursor()
    cursor.execute(query)
    return cursor.fetchone()
'''


def _cypher(query: str, params=None) -> str:
    """Run Cypher via docker exec."""
    full_query = query.strip()
    if params:
        for k, v in params.items():
            if isinstance(v, str):
                escaped = v.replace("\\", "\\\\").replace("'", "\\'").replace('"', '\\"')
                full_query = full_query.replace(f"${k}", f"'{escaped}'")
            elif isinstance(v, (int, float)):
                full_query = full_query.replace(f"${k}", str(v))
            elif v is None:
                full_query = full_query.replace(f"${k}", "null")

    result = subprocess.run(
        [
            "docker", "exec", "neo4j-brain", "cypher-shell",
            "-u", "neo4j", "-p", "brain-neo4j-please-change",
            full_query,
        ],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        print(f"  CYPHER ERROR: {result.stderr.strip()[:200]}")
    return result.stdout.strip()


def _merge_atom(atom: dict) -> None:
    """MERGE a single atom into Neo4j using parameterized Cypher."""
    atom_type = atom["type"]
    parts = atom_type.split("_")
    label = "".join(p.capitalize() for p in parts)
    if not label.endswith("Atom"):
        label += "Atom"

    payload = atom.get("payload", {})
    payload_json = json.dumps(payload, default=str)

    cypher = f"""
MERGE (n:Atom:{label} {{id: '{atom["id"]}', org_id: {atom["org_id"]}}})
SET n.type = '{atom["type"]}',
    n.schema_version = 'atom.v1',
    n.event_time = datetime('{_NOW}'),
    n.ingest_time = datetime('{_NOW}'),
    n.valid_from = datetime('{_NOW}'),
    n.source_system = '{atom.get("source_system", "")}',
    n.detection_method = '{atom.get("detection_method", "deterministic")}',
    n.confidence = {atom.get("confidence", 1.0)},
    n.evidence = '{_esc(atom.get("evidence", ""))}',
    n.change_id = '{atom.get("change_id", "")}',
    n.change_id_confidence = {atom.get("change_id_confidence", 0.0)},
    n.summary = '{_esc(payload.get("summary") or payload.get("title") or "")}',
    n.title = '{_esc(payload.get("title", ""))}',
    n.payload = '{_esc(payload_json)}',
    n.status = '{payload.get("status", "")}',
    n.primary_owner = '{_esc(payload.get("primary_owner") or payload.get("actor") or "")}',
    n.readiness_band = '{payload.get("readiness_band", "")}',
    n.repo = '{_esc(payload.get("repo", ""))}',
    n.path = '{_esc(payload.get("path", ""))}',
    n.severity = '{_esc(payload.get("severity", ""))}',
    n.files_json = '{_esc(json.dumps(payload.get("files") or []))}',
    n.affected_services_json = '{_esc(json.dumps(payload.get("affected_services") or []))}'
RETURN n.id
"""
    out = _cypher(cypher)
    print(f"  [{label}] {atom['id']}: {out or 'OK'}")


def _esc(s: str) -> str:
    if not s:
        return ""
    return s.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace('"', '\\"')


def seed_pr3_clean():
    print("\n=== PR #3 (Clean) — ChangeAtom + DecisionAtom + CodeAtom + FunctionAtoms ===")

    _merge_atom({
        "id": CHG_ID_CLEAN,
        "org_id": 1,
        "type": "change",
        "source_system": "change_correlator",
        "detection_method": "deterministic",
        "confidence": 1.0,
        "change_id": CHG_ID_CLEAN,
        "change_id_confidence": 1.0,
        "evidence": "feat: add secure user service",
        "payload": {
            "title": "feat: add secure user service",
            "status": "intent",
            "origin": "propagated",
            "primary_owner": "jimil-ct",
            "affected_services": [],
            "decision_count": 1,
            "risk_count": 0,
            "risk_count_critical": 0,
            "feedback_count": 0,
            "agent_action_count": 0,
            "verification_count": 0,
            "readiness_score": 70,
            "readiness_band": "warn",
            "readiness_components": {
                "plan_check": 0.0,
                "ci": 0.0,
                "risk": 0.1,
                "human_review": 0.0,
                "precedent": 1.0,
                "rollback": 1.0,
                "antipattern": 1.0,
                "service_crit": 0.0,
                "agent_track": 1.0,
            },
            "readiness_weights_version": "prs_v2",
            "readiness_confidence": 0.45,
            "readiness_computed_at": _NOW,
        },
    })

    _merge_atom({
        "id": "dec_1_pr_jimil-ct/Test-repo_3",
        "org_id": 1,
        "type": "decision",
        "source_system": "github_extractor",
        "detection_method": "deterministic",
        "confidence": 1.0,
        "change_id": CHG_ID_CLEAN,
        "change_id_confidence": 1.0,
        "evidence": "feat: add secure user service",
        "payload": {
            "title": "feat: add secure user service",
            "summary": "feat: add secure user service",
            "rationale": "Adds secure user service with parameterized queries, env-var credentials, PBKDF2 hashing",
            "actor": "jimil-ct",
            "repo": "jimil-ct/Test-repo",
            "pr_number": 3,
            "pr_url": "https://github.com/jimil-ct/Test-repo/pull/3",
            "files": [{"path": "src/user_service.py", "additions": 42, "deletions": 0}],
            "kind": "pr_open",
        },
    })

    _merge_atom({
        "id": "repo_1_jimil-ct_Test-repo",
        "org_id": 1,
        "type": "repo",
        "source_system": "code_extractor",
        "detection_method": "deterministic",
        "confidence": 1.0,
        "change_id": CHG_ID_CLEAN,
        "change_id_confidence": 1.0,
        "payload": {
            "name": "Test-repo",
            "provider": "github",
            "url": "https://github.com/jimil-ct/Test-repo",
            "default_branch": "main",
            "visibility": "private",
        },
    })

    _merge_atom({
        "id": "code_1_jimil-ct_Test-repo_src_user_service.py",
        "org_id": 1,
        "type": "code",
        "source_system": "code_extractor",
        "detection_method": "deterministic",
        "confidence": 1.0,
        "change_id": CHG_ID_CLEAN,
        "change_id_confidence": 1.0,
        "payload": {
            "repo": "jimil-ct/Test-repo",
            "path": "src/user_service.py",
            "language": "python",
            "commit_sha": "abc123clean",
            "snippet": PR3_CLEAN_CONTENT[:2048],
        },
    })

    for fn_name, fn_line in [
        ("get_db_connection", 11), ("hash_password", 18),
        ("generate_token", 25), ("get_user", 29), ("create_user", 34),
    ]:
        _merge_atom({
            "id": f"fn_code_1_jimil-ct_Test-repo_src_user_service.py_{fn_name}_{fn_line}",
            "org_id": 1,
            "type": "function",
            "source_system": "code_extractor",
            "detection_method": "ast",
            "confidence": 0.95,
            "change_id": CHG_ID_CLEAN,
            "change_id_confidence": 1.0,
            "payload": {
                "repo": "jimil-ct/Test-repo",
                "path": "src/user_service.py",
                "name": fn_name,
                "line_start": fn_line,
                "language": "python",
            },
        })

    _merge_atom({
        "id": "person_1_jimil-ct",
        "org_id": 1,
        "type": "person",
        "source_system": "github_extractor",
        "detection_method": "deterministic",
        "confidence": 1.0,
        "change_id": CHG_ID_CLEAN,
        "change_id_confidence": 1.0,
        "payload": {
            "name": "jimil-ct",
            "provider": "github",
            "actor": "jimil-ct",
        },
    })


def seed_pr4_risky():
    print("\n=== PR #4 (Risky) — ChangeAtom + DecisionAtom + CodeAtom + ThreatAtoms ===")

    _merge_atom({
        "id": CHG_ID_RISKY,
        "org_id": 1,
        "type": "change",
        "source_system": "change_correlator",
        "detection_method": "deterministic",
        "confidence": 1.0,
        "change_id": CHG_ID_RISKY,
        "change_id_confidence": 1.0,
        "evidence": "feat: add payment processing service",
        "payload": {
            "title": "feat: add payment processing service",
            "status": "intent",
            "origin": "propagated",
            "primary_owner": "jimil-ct",
            "affected_services": [],
            "decision_count": 1,
            "risk_count": 5,
            "risk_count_critical": 4,
            "feedback_count": 0,
            "agent_action_count": 0,
            "verification_count": 0,
            "readiness_score": 10,
            "readiness_band": "blocked",
            "readiness_components": {
                "plan_check": 0.0,
                "ci": 0.0,
                "risk": 0.05,
                "human_review": 0.0,
                "precedent": 0.2,
                "rollback": 0.4,
                "antipattern": 0.1,
                "service_crit": 0.2,
                "agent_track": 0.5,
            },
            "readiness_weights_version": "prs_v2",
            "readiness_confidence": 0.35,
            "readiness_computed_at": _NOW,
        },
    })

    _merge_atom({
        "id": "dec_1_pr_jimil-ct/Test-repo_4",
        "org_id": 1,
        "type": "decision",
        "source_system": "github_extractor",
        "detection_method": "deterministic",
        "confidence": 1.0,
        "change_id": CHG_ID_RISKY,
        "change_id_confidence": 1.0,
        "evidence": "feat: add payment processing service",
        "payload": {
            "title": "feat: add payment processing service",
            "summary": "feat: add payment processing service",
            "rationale": "Adds payment service with hardcoded API keys, pickle deserialization, shell injection, MD5, SQL injection",
            "actor": "jimil-ct",
            "repo": "jimil-ct/Test-repo",
            "pr_number": 4,
            "pr_url": "https://github.com/jimil-ct/Test-repo/pull/4",
            "files": [{"path": "src/payment_service.py", "additions": 28, "deletions": 0}],
            "kind": "pr_open",
        },
    })

    _merge_atom({
        "id": "code_1_jimil-ct_Test-repo_src_payment_service.py",
        "org_id": 1,
        "type": "code",
        "source_system": "code_extractor",
        "detection_method": "deterministic",
        "confidence": 1.0,
        "change_id": CHG_ID_RISKY,
        "change_id_confidence": 1.0,
        "payload": {
            "repo": "jimil-ct/Test-repo",
            "path": "src/payment_service.py",
            "language": "python",
            "commit_sha": "def456risky",
            "snippet": PR4_RISKY_CONTENT[:2048],
        },
    })

    for fn_name, fn_line in [
        ("process_refund", 12), ("run_report", 16),
        ("verify_payment", 20), ("get_transaction", 24),
    ]:
        _merge_atom({
            "id": f"fn_code_1_jimil-ct_Test-repo_src_payment_service.py_{fn_name}_{fn_line}",
            "org_id": 1,
            "type": "function",
            "source_system": "code_extractor",
            "detection_method": "ast",
            "confidence": 0.95,
            "change_id": CHG_ID_RISKY,
            "change_id_confidence": 1.0,
            "payload": {
                "repo": "jimil-ct/Test-repo",
                "path": "src/payment_service.py",
                "name": fn_name,
                "line_start": fn_line,
                "language": "python",
            },
        })

    threats = [
        ("Hardcoded secret/API key", "high", "CWE-798",
         "STRIPE_API_KEY and DB_PASSWORD hardcoded as string literals"),
        ("Insecure deserialization (pickle)", "high", "CWE-502",
         "pickle.loads called on user_input without validation"),
        ("Shell injection risk", "high", "CWE-78",
         "subprocess.Popen with shell=True and f-string interpolation"),
        ("Weak cryptographic hash (MD5)", "medium", "CWE-328",
         "hashlib.md5 used for payment verification checksum"),
        ("Possible SQL Injection", "high", "CWE-89",
         "f-string SQL query: SELECT * FROM transactions WHERE id = \\'{tx_id}\\'"),
    ]
    for title, severity, cwe, evidence in threats:
        thr_id = f"thr_1_pr4_{cwe}_{hash(title) & 0xFFFF:04x}"
        _merge_atom({
            "id": thr_id,
            "org_id": 1,
            "type": "threat",
            "source_system": "github_extractor:diff_scan",
            "detection_method": "pattern",
            "confidence": 0.7,
            "change_id": CHG_ID_RISKY,
            "change_id_confidence": 1.0,
            "evidence": evidence,
            "payload": {
                "title": title,
                "severity": severity,
                "cwe_id": cwe,
                "affected_repo": "jimil-ct/Test-repo",
                "summary": f"{title} detected in src/payment_service.py",
                "suggested_remediation": None,
            },
        })


if __name__ == "__main__":
    seed_pr3_clean()
    seed_pr4_risky()
    print("\n=== Verification ===")
    out = _cypher(
        "MATCH (n) WHERE n.change_id IN ['chg_test_pr3_clean', 'chg_test_pr4_risky'] "
        "RETURN n.change_id, labels(n)[0] AS label, n.id, n.type, n.title, n.severity "
        "ORDER BY n.change_id, label"
    )
    print(out)
    print("\n[DONE]")
