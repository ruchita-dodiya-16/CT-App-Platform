"""Unit tests for :mod:`services.mcp_security.graph_review.detector`.

These exercise the full indexer → detector pipeline on tiny inline fixtures
to confirm representative rules fire on known-bad code and stay quiet on
properly mitigated variants. They run without the service-layer triage /
PERIL / suppression stages so a pure detector regression shows up cleanly.
"""

from __future__ import annotations

import pytest

from services.mcp_security.graph_review.detector import run_detectors
from services.mcp_security.graph_review.indexer import VirtualRepo, index_virtual_repo


@pytest.fixture(autouse=True)
def _clean_users_table():
    """Bypass the DB-backed root autouse fixture (no DB needed here)."""
    yield


def _detect(files: dict[str, str]) -> list:
    repo = VirtualRepo.from_iter(
        [{"path": p, "content": c} for p, c in files.items()],
    )
    index_result = index_virtual_repo(repo=repo, repo_id="test")
    return run_detectors(graph=index_result.merged, repo=repo)


def _rule_ids(findings) -> set[str]:
    return {f.rule_id for f in findings}


# ── GR_INJ_001: SQL injection via f-string ──────────────────────────────


def test_sqli_fstring_positive():
    findings = _detect(
        {
            "app/main.py": (
                "from fastapi import FastAPI\n"
                "from .db import query\n"
                "app = FastAPI()\n"
                "\n"
                '@app.get("/users/{user_id}")\n'
                "def read_user(user_id: str):\n"
                "    return query(user_id)\n"
            ),
            "app/db.py": (
                "import sqlite3\n"
                "conn = sqlite3.connect(':memory:')\n"
                "\n"
                "def query(user_id: str):\n"
                "    return conn.execute(f'SELECT * FROM u WHERE id={user_id}').fetchall()\n"
            ),
        }
    )
    assert "GR_INJ_001" in _rule_ids(findings)


def test_sqli_parameterised_negative():
    """Parameter binding — no f-string — should not trip GR_INJ_001."""
    findings = _detect(
        {
            "app/main.py": (
                "from fastapi import FastAPI\n"
                "from .db import query\n"
                "app = FastAPI()\n"
                "\n"
                '@app.get("/users/{user_id}")\n'
                "def read_user(user_id: str):\n"
                "    return query(user_id)\n"
            ),
            "app/db.py": (
                "import sqlite3\n"
                "conn = sqlite3.connect(':memory:')\n"
                "\n"
                "def query(user_id: str):\n"
                "    return conn.execute('SELECT * FROM u WHERE id = ?', (user_id,)).fetchall()\n"
            ),
        }
    )
    assert "GR_INJ_001" not in _rule_ids(findings)


# ── GR_SEC_001: hardcoded secret ────────────────────────────────────────


def test_hardcoded_secret_positive():
    findings = _detect(
        {
            "app/settings.py": ("API_KEY = 'sk_live_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890'\n"),
        }
    )
    assert "GR_SEC_001" in _rule_ids(findings)


def test_secret_from_env_negative():
    """Reading a secret from os.environ is the correct pattern."""
    findings = _detect(
        {
            "app/settings.py": ("import os\nAPI_KEY = os.environ['API_KEY']\n"),
        }
    )
    assert "GR_SEC_001" not in _rule_ids(findings)


# ── GR_BOA_001: broken object-level auth on path param ─────────────────


def test_broken_object_auth_positive():
    findings = _detect(
        {
            "app/main.py": (
                "from fastapi import FastAPI\n"
                "from .db import query\n"
                "app = FastAPI()\n"
                "\n"
                '@app.get("/users/{user_id}")\n'
                "def read_user(user_id: str):\n"
                "    return query(user_id)\n"
            ),
            "app/db.py": (
                "import sqlite3\n"
                "conn = sqlite3.connect(':memory:')\n"
                "\n"
                "def query(user_id: str):\n"
                "    return conn.execute(f'SELECT * FROM u WHERE id={user_id}').fetchall()\n"
            ),
        }
    )
    assert "GR_BOA_001" in _rule_ids(findings)


# ── GR_MSP_001: admin-scoped mutation without state precondition ────────


def test_admin_reset_without_state_precondition_positive():
    findings = _detect(
        {
            "app/main.py": (
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n"
                "\n"
                '@app.post("/admin/reset")\n'
                "def reset_everything():\n"
                '    return {"ok": True}\n'
            ),
        }
    )
    # GR_MSP_001 fires on admin-path POST/DELETE/PUT with no guard + no state check.
    assert "GR_MSP_001" in _rule_ids(findings)


# ── location resolution: file-scope rule points at the secret line ─────


def test_secret_finding_anchors_at_definition_line():
    findings = _detect(
        {
            "app/settings.py": (
                "import os\n# an inline secret\nAPI_KEY = 'sk_live_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890'\n"
            ),
        }
    )
    secret = next(f for f in findings if f.rule_id == "GR_SEC_001")
    # The finding must anchor at the settings.py file at a non-zero line.
    assert secret.where.startswith("app/settings.py:")
    start = int(secret.where.split(":", 1)[1].split("-", 1)[0])
    assert start >= 1
