#!/usr/bin/env python3
"""Emit raw.git payloads for PR #3 (clean) and PR #4 (risky) to Redpanda.

Usage:
    python brain/scripts/emit_test_prs.py

Requires: kafka-python-ng  (pip install kafka-python-ng)
Or run via: docker exec redpanda rpk topic produce raw.git  (stdin JSON)
"""

import json
import subprocess
import sys
from datetime import datetime, timezone

_NOW = datetime.now(timezone.utc).isoformat()

PR3_CLEAN_CONTENT = '''\
"""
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

PR3_DIFF = '''\
diff --git a/src/user_service.py b/src/user_service.py
new file mode 100644
index 0000000..eaefec9
--- /dev/null
+++ b/src/user_service.py
@@ -0,0 +1,42 @@
+"""
+User service with secure coding practices.
+"""
+import os
+import hashlib
+import secrets
+from datetime import datetime, timezone
+
+
+def get_db_connection():
+    host = os.environ.get("DB_HOST", "localhost")
+    user = os.environ.get("DB_USER")
+    password = os.environ.get("DB_PASSWORD")
+    return {"host": host, "user": user, "password": password}
+
+
+def hash_password(password: str, salt: bytes = None) -> tuple[str, bytes]:
+    if salt is None:
+        salt = secrets.token_bytes(32)
+    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100000)
+    return key.hex(), salt
+
+
+def generate_token() -> str:
+    return secrets.token_urlsafe(32)
+
+
+def get_user(conn, user_id: int) -> dict:
+    cursor = conn.cursor()
+    cursor.execute("SELECT id, username, email FROM users WHERE id = %s", (user_id,))
+    return cursor.fetchone()
+
+
+def create_user(conn, username: str, email: str, password: str) -> dict:
+    pw_hash, salt = hash_password(password)
+    cursor = conn.cursor()
+    cursor.execute(
+        "INSERT INTO users (username, email, password_hash, salt, created_at) VALUES (%s, %s, %s, %s, %s)",
+        (username, email, pw_hash, salt.hex(), datetime.now(timezone.utc)),
+    )
+    conn.commit()
+    return {"username": username, "status": "created"}
'''

PR4_RISKY_CONTENT = '''\
"""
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
    query = f"SELECT * FROM transactions WHERE id = '{tx_id}'"
    cursor = conn.cursor()
    cursor.execute(query)
    return cursor.fetchone()
'''

PR4_DIFF = '''\
diff --git a/src/payment_service.py b/src/payment_service.py
new file mode 100644
index 0000000..9b847cc
--- /dev/null
+++ b/src/payment_service.py
@@ -0,0 +1,28 @@
+"""
+Payment processing service.
+"""
+import os
+import pickle
+import subprocess
+import hashlib
+
+STRIPE_API_KEY = "sk_test_HARDCODED_KEY_DO_NOT_USE_IN_PRODUCTION_1234567890"
+DB_PASSWORD = "production_db_p@ss!"
+
+def process_refund(user_input):
+    data = pickle.loads(user_input)
+    return data
+
+def run_report(report_name):
+    result = subprocess.Popen(f"generate_report {report_name}", shell=True)
+    return result
+
+def verify_payment(amount):
+    checksum = hashlib.md5(str(amount).encode()).hexdigest()
+    return checksum
+
+def get_transaction(conn, tx_id):
+    query = f"SELECT * FROM transactions WHERE id = '{tx_id}'"
+    cursor = conn.cursor()
+    cursor.execute(query)
+    return cursor.fetchone()
'''


PAYLOADS = [
    {
        "kind": "pr_open",
        "event_kind": "pull_request.opened",
        "org_id": 1,
        "repo": "jimil-ct/Test-repo",
        "pull_request": {
            "number": 3,
            "title": "feat: add secure user service",
            "body": (
                "## Summary\n"
                "- Adds `src/user_service.py` with secure coding practices\n"
                "- Uses parameterized SQL queries (no injection risk)\n"
                "- Credentials loaded from environment variables (no hardcoded secrets)\n"
                "- Password hashing with PBKDF2-HMAC-SHA256 + random salt\n"
                "- Token generation via `secrets.token_urlsafe`\n"
                "\n## Test plan\n"
                "- [ ] Verify Brain classifies this as READY or CAUTION\n"
                "- [ ] Confirm no ThreatAtoms generated for hardcoded secrets\n"
            ),
            "html_url": "https://github.com/jimil-ct/Test-repo/pull/3",
            "user": {"login": "jimil-ct"},
            "head": {"ref": "test/clean-user-service-1778662479"},
            "base": {"ref": "main"},
            "state": "open",
            "merged": False,
        },
        "actor": "jimil-ct",
        "files": [
            {
                "path": "src/user_service.py",
                "content": PR3_CLEAN_CONTENT,
                "patch": PR3_DIFF,
                "change_type": "added",
                "additions": 42,
                "deletions": 0,
            }
        ],
        "diff": PR3_DIFF,
        "pr_body": (
            "## Summary\n"
            "- Adds `src/user_service.py` with secure coding practices\n"
            "- Uses parameterized SQL queries (no injection risk)\n"
            "- Credentials loaded from environment variables (no hardcoded secrets)\n"
            "- Password hashing with PBKDF2-HMAC-SHA256 + random salt\n"
            "- Token generation via `secrets.token_urlsafe`\n"
        ),
        "head_sha": "abc123clean",
        "commit_sha": "abc123clean",
        "event_time": _NOW,
        "ref": "test/clean-user-service-1778662479",
        "raw": {},
    },
    {
        "kind": "pr_open",
        "event_kind": "pull_request.opened",
        "org_id": 1,
        "repo": "jimil-ct/Test-repo",
        "pull_request": {
            "number": 4,
            "title": "feat: add payment processing service",
            "body": (
                "## Summary\n"
                "- Adds `src/payment_service.py` for payment processing\n"
                "- Handles refunds, report generation, payment verification, and transaction lookup\n"
                "\n## Test plan\n"
                "- [ ] Verify Brain classifies this as BLOCKED (contains multiple vulnerabilities)\n"
                "- [ ] Confirm ThreatAtoms generated for: hardcoded credentials, pickle deserialization, "
                "command injection, MD5 usage, SQL injection\n"
            ),
            "html_url": "https://github.com/jimil-ct/Test-repo/pull/4",
            "user": {"login": "jimil-ct"},
            "head": {"ref": "test/risky-payment-service-1778662556"},
            "base": {"ref": "main"},
            "state": "open",
            "merged": False,
        },
        "actor": "jimil-ct",
        "files": [
            {
                "path": "src/payment_service.py",
                "content": PR4_RISKY_CONTENT,
                "patch": PR4_DIFF,
                "change_type": "added",
                "additions": 28,
                "deletions": 0,
            }
        ],
        "diff": PR4_DIFF,
        "pr_body": (
            "## Summary\n"
            "- Adds `src/payment_service.py` for payment processing\n"
            "- Handles refunds, report generation, payment verification, and transaction lookup\n"
        ),
        "head_sha": "def456risky",
        "commit_sha": "def456risky",
        "event_time": _NOW,
        "ref": "test/risky-payment-service-1778662556",
        "raw": {},
    },
]


def emit_via_rpk():
    """Produce each payload to raw.git via docker exec rpk."""
    for i, payload in enumerate(PAYLOADS):
        pr_num = payload["pull_request"]["number"]
        msg = json.dumps(payload, default=str)
        print(f"[emit] PR #{pr_num} → raw.git ({len(msg)} bytes)")
        result = subprocess.run(
            [
                "docker", "exec", "-i", "redpanda",
                "rpk", "topic", "produce", "raw.git",
                "--key", str(payload["org_id"]),
            ],
            input=msg.encode(),
            capture_output=True,
            timeout=15,
        )
        if result.returncode == 0:
            print(f"[emit] PR #{pr_num} ✓  stdout={result.stdout.decode().strip()}")
        else:
            print(f"[emit] PR #{pr_num} FAIL  stderr={result.stderr.decode().strip()}")
            sys.exit(1)

    print("\n[emit] Done — both payloads produced to raw.git")


if __name__ == "__main__":
    emit_via_rpk()
