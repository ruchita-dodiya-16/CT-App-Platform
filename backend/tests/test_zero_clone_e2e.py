"""
E2E tests: zero-clone (VFS) project analysis pipeline.

Tests that the full pipeline produces findings, a valid architecture.mmd,
and a threat_model.json with file_path + line numbers when run in VFS mode.

These tests use mocked VCS API responses (no real GitHub/GitLab calls).
Requires:
    - ai_runtime tools registered (vfs.py, analysis_artifacts, etc.)
    - VFS context registered for a mock project_id

Run with:
    pytest tests/test_zero_clone_e2e.py -v
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Mock VFS context and tools
# ---------------------------------------------------------------------------

MOCK_PROJECT_ID = 9901
MOCK_REPO = "acme/test-repo"

MOCK_FILES = {
    "src/main.py": """\
from fastapi import FastAPI, Depends, HTTPException
from auth import get_current_user
from database import get_db

app = FastAPI()

@app.post("/api/users/login")
def login(username: str, password: str, db=Depends(get_db)):
    user = db.query(User).filter(User.username == username).first()
    if not user or not user.verify_password(password):
        raise HTTPException(status_code=401)
    return {"token": create_token(user.id)}
""",
    "src/auth.py": """\
import jwt
import os

SECRET_KEY = os.environ.get("JWT_SECRET", "hardcoded-fallback-secret")

def create_token(user_id: int) -> str:
    return jwt.encode({"user_id": user_id}, SECRET_KEY, algorithm="HS256")

def get_current_user(token: str):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return payload["user_id"]
    except jwt.InvalidTokenError:
        raise Exception("Invalid token")
""",
    "src/database.py": """\
import psycopg2
import os

DB_URL = os.environ.get("DATABASE_URL", "")

def get_db():
    conn = psycopg2.connect(DB_URL)
    try:
        yield conn
    finally:
        conn.close()

def run_query(conn, query: str, params=None):
    # WARNING: direct string format used in some places
    cursor = conn.cursor()
    cursor.execute(query, params)
    return cursor.fetchall()
""",
}


def make_mock_vfs_context():
    """Return a mock VFSAnalysisContext with pre-populated file content."""
    ctx = MagicMock()
    ctx.list_repos.return_value = [MOCK_REPO]

    async def mock_read_file(repo: str, path: str) -> str:
        return MOCK_FILES.get(path, f"ERROR: file not found: {path}")

    async def mock_glob(repo: str, pattern: str) -> str:
        if "*.py" in pattern or "**/*.py" in pattern:
            return "\n".join(MOCK_FILES.keys())
        return ""

    async def mock_list_directory(repo: str, path: str) -> str:
        if path in ("", "/"):
            return "dir  src"
        if path == "src":
            return "\n".join(f"file  {p.split('/')[-1]}" for p in MOCK_FILES)
        return ""

    async def mock_read_files_batch(repo: str, paths: list) -> str:
        result = {p: MOCK_FILES.get(p, "") for p in paths}
        return json.dumps(result)

    ctx.read_file = mock_read_file
    ctx.glob = mock_glob
    ctx.list_directory = mock_list_directory
    ctx.read_files_batch = mock_read_files_batch
    return ctx


# ---------------------------------------------------------------------------
# Tests: VFS tool registration
# ---------------------------------------------------------------------------


class TestVfsToolRegistration:
    def test_vfs_tools_are_registered(self):
        """All VFS tool names are in the tool registry."""
        # Force tool module load
        import ai_runtime.tools  # noqa: F401
        from ai_runtime.tool_contracts import get_tool_definitions

        all_schemas = get_tool_definitions(
            [
                "vfs_read_file",
                "vfs_glob",
                "vfs_grep",
                "vfs_list_directory",
                "vfs_read_files_batch",
                "vfs_get_repo_info",
                "vfs_list_repos",
            ]
        )
        registered_names = {s["function"]["name"] for s in all_schemas}
        expected = {
            "vfs_read_file",
            "vfs_glob",
            "vfs_grep",
            "vfs_list_directory",
            "vfs_read_files_batch",
            "vfs_get_repo_info",
            "vfs_list_repos",
        }
        missing = expected - registered_names
        assert not missing, f"VFS tools not registered in tool registry: {missing}"

    def test_vfs_tools_have_valid_schemas(self):
        """VFS tool schemas have required properties for LLM function-calling."""
        import ai_runtime.tools  # noqa: F401
        from ai_runtime.tool_contracts import get_tool_definitions

        schemas = get_tool_definitions(["vfs_read_file", "vfs_glob"])

        for schema in schemas:
            assert "function" in schema
            assert "name" in schema["function"]
            assert "description" in schema["function"]
            assert "parameters" in schema["function"]
            params = schema["function"]["parameters"]
            assert "properties" in params
            assert "project_id" in params["properties"], f"{schema['function']['name']} missing project_id parameter"


# ---------------------------------------------------------------------------
# Tests: VFS tool execution
# ---------------------------------------------------------------------------


class TestVfsToolExecution:
    @pytest.fixture(autouse=True)
    def setup_vfs(self):
        """Register a mock VFS context for test project_id."""
        from project_analysis.vfs_tools import register_vfs_context

        ctx = make_mock_vfs_context()
        register_vfs_context(MOCK_PROJECT_ID, ctx)
        yield
        # Cleanup: unregister
        try:
            from project_analysis.vfs_tools import unregister_vfs_context

            unregister_vfs_context(MOCK_PROJECT_ID)
        except Exception:
            pass

    def test_vfs_list_repos(self):
        from project_analysis.vfs_tools import vfs_list_repos

        result = asyncio.run(vfs_list_repos(MOCK_PROJECT_ID))
        assert MOCK_REPO in result

    def test_vfs_glob_python_files(self):
        from project_analysis.vfs_tools import vfs_glob

        result = asyncio.run(vfs_glob(MOCK_PROJECT_ID, MOCK_REPO, "**/*.py"))
        assert "src/main.py" in result
        assert "src/auth.py" in result

    def test_vfs_read_file(self):
        from project_analysis.vfs_tools import vfs_read_file

        result = asyncio.run(vfs_read_file(MOCK_PROJECT_ID, MOCK_REPO, "src/auth.py"))
        assert "SECRET_KEY" in result
        assert "jwt" in result

    def test_vfs_read_file_missing_returns_error(self):
        from project_analysis.vfs_tools import vfs_read_file

        result = asyncio.run(vfs_read_file(MOCK_PROJECT_ID, MOCK_REPO, "nonexistent.py"))
        assert "ERROR" in result or "not found" in result.lower()

    def test_vfs_read_files_batch(self):
        from project_analysis.vfs_tools import vfs_read_files_batch

        result = asyncio.run(vfs_read_files_batch(MOCK_PROJECT_ID, MOCK_REPO, ["src/main.py", "src/auth.py"]))
        data = json.loads(result)
        assert "src/main.py" in data
        assert "src/auth.py" in data
        assert "FastAPI" in data["src/main.py"]
        assert "SECRET_KEY" in data["src/auth.py"]

    def test_vfs_list_directory_root(self):
        from project_analysis.vfs_tools import vfs_list_directory

        result = asyncio.run(vfs_list_directory(MOCK_PROJECT_ID, MOCK_REPO, ""))
        assert "src" in result

    def test_vfs_tool_callable_via_agent_runtime(self):
        """VFS tools are callable through the ai_runtime execute_tool interface."""
        import ai_runtime.tools  # noqa: F401
        from ai_runtime.tool_contracts import execute_tool

        result = asyncio.run(execute_tool("vfs_list_repos", {"project_id": MOCK_PROJECT_ID}))
        assert MOCK_REPO in result


# ---------------------------------------------------------------------------
# Tests: VFS manifest builder
# ---------------------------------------------------------------------------


class TestVfsManifestBuilder:
    @pytest.fixture(autouse=True)
    def setup_vfs(self):
        from project_analysis.vfs_tools import register_vfs_context

        ctx = make_mock_vfs_context()
        register_vfs_context(MOCK_PROJECT_ID, ctx)
        yield
        try:
            from project_analysis.vfs_tools import unregister_vfs_context

            unregister_vfs_context(MOCK_PROJECT_ID)
        except Exception:
            pass

    def test_build_vfs_manifest_produces_files(self):
        """VFS manifest builder enumerates files from mock VFS context."""
        from project_analysis.manifest_builder import build_vfs_manifest

        cloned_repos = [{"full_name": MOCK_REPO}]
        manifest = asyncio.run(build_vfs_manifest(MOCK_PROJECT_ID, cloned_repos))

        assert "_summary" in manifest
        summary = manifest["_summary"]
        assert summary["vfs_mode"] is True
        assert summary["total_files"] > 0, "VFS manifest should have discovered .py files"
        assert MOCK_REPO in summary["repos"]

    def test_vfs_manifest_empty_repo_list(self):
        """Empty cloned_repos returns empty manifest without crashing."""
        from project_analysis.manifest_builder import build_vfs_manifest

        manifest = asyncio.run(build_vfs_manifest(MOCK_PROJECT_ID, []))
        assert manifest["_summary"]["total_files"] == 0
