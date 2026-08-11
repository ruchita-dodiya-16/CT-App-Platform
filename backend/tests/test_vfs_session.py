"""Unit tests for VFSSessionManager and VFSAnalysisContext."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from project_analysis.vfs_session import (
    VFSAnalysisContext,
    VFSSessionManager,
    get_vfs_session_manager,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_mock_session(full_name: str = "testorg/testrepo", session_id: str = "sid-1"):
    """Build a minimal fake RepoSession."""
    from services.vcs_content_service import RepoSession

    owner, repo = full_name.split("/", 1)
    return RepoSession(
        session_id=session_id,
        org_id=1,
        owner=owner,
        repo=repo,
        ref="abc123def456abc123def456abc123def456abc1",
        full_name=full_name,
        provider="github",
        tree=[
            {"path": "src/main.py", "type": "blob", "sha": "sha1", "size": 100},
        ],
        created_at=datetime.now(timezone.utc),
        tree_cache_key=f"vcs:tree:1:{full_name}:abc123",
        file_cache_prefix=f"vcs:file:1:{full_name}:abc123:",
    )


@pytest.fixture
def mock_repo_session():
    return _make_mock_session()


@pytest.fixture
def manager():
    return VFSSessionManager()


# ---------------------------------------------------------------------------
# VFSAnalysisContext
# ---------------------------------------------------------------------------


class TestVFSAnalysisContext:
    def test_vfs_analysis_context_get_session(self):
        """Returns correct session by full_name."""
        session = _make_mock_session("org/repo")
        ctx = VFSAnalysisContext(
            analysis_id="run-123",
            sessions={"org/repo": session},
        )
        assert ctx.get_session("org/repo") is session

    def test_vfs_analysis_context_get_session_missing(self):
        """Returns None for unknown full_name."""
        ctx = VFSAnalysisContext(analysis_id="run-123")
        assert ctx.get_session("missing/repo") is None

    def test_vfs_analysis_context_list_repos(self):
        """Returns all registered full_names."""
        s1 = _make_mock_session("org/repo1")
        s2 = _make_mock_session("org/repo2")
        ctx = VFSAnalysisContext(
            analysis_id="run-123",
            sessions={"org/repo1": s1, "org/repo2": s2},
        )
        repos = ctx.list_repos()
        assert set(repos) == {"org/repo1", "org/repo2"}

    def test_vfs_analysis_context_list_repos_empty(self):
        """Returns empty list when no sessions registered."""
        ctx = VFSAnalysisContext(analysis_id="run-empty")
        assert ctx.list_repos() == []

    def test_to_repo_context_list(self):
        """Returns list with vfs_session_id, ref, owner, repo fields."""
        session = _make_mock_session("testorg/testrepo", session_id="my-session-id")
        ctx = VFSAnalysisContext(
            analysis_id="run-123",
            sessions={"testorg/testrepo": session},
        )
        result = ctx.to_repo_context_list()
        assert len(result) == 1
        item = result[0]
        assert item["full_name"] == "testorg/testrepo"
        assert item["vfs_session_id"] == "my-session-id"
        assert item["ref"] == session.ref
        assert item["owner"] == "testorg"
        assert item["repo"] == "testrepo"

    def test_to_repo_context_list_multiple(self):
        """All sessions are serialized."""
        s1 = _make_mock_session("org/repo1", "s1")
        s2 = _make_mock_session("org/repo2", "s2")
        ctx = VFSAnalysisContext(
            analysis_id="run-123",
            sessions={"org/repo1": s1, "org/repo2": s2},
        )
        items = ctx.to_repo_context_list()
        assert len(items) == 2
        session_ids = {i["vfs_session_id"] for i in items}
        assert session_ids == {"s1", "s2"}


# ---------------------------------------------------------------------------
# VFSSessionManager
# ---------------------------------------------------------------------------


class TestVFSSessionManagerCreateContext:
    @pytest.mark.asyncio
    async def test_create_analysis_context_success(self):
        """Mocks VCSContentService; returns context with sessions."""
        mock_session = _make_mock_session("testorg/testrepo")
        mock_svc = MagicMock()
        mock_svc.init_repo_session = AsyncMock(return_value=mock_session)

        manager = VFSSessionManager()
        with patch(
            "services.vcs_content_service.get_vcs_content_service",
            return_value=mock_svc,
        ):
            ctx = await manager.create_analysis_context(
                analysis_id="run-001",
                repos=[{"owner": "testorg", "repo": "testrepo", "ref": "main"}],
                org_id=1,
            )

        assert ctx.analysis_id == "run-001"
        assert "testorg/testrepo" in ctx.sessions
        mock_svc.init_repo_session.assert_called_once_with(
            org_id=1,
            owner="testorg",
            repo="testrepo",
            ref="main",
            provider="github",
        )

    @pytest.mark.asyncio
    async def test_create_analysis_context_partial_failure(self):
        """One repo fails; others succeed; no exception raised."""
        good_session = _make_mock_session("org/good")
        call_count = 0

        async def _init_side_effect(**kwargs):
            nonlocal call_count
            call_count += 1
            if kwargs["repo"] == "bad":
                raise RuntimeError("API failure")
            return good_session

        mock_svc = MagicMock()
        mock_svc.init_repo_session = AsyncMock(side_effect=_init_side_effect)

        manager = VFSSessionManager()
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            ctx = await manager.create_analysis_context(
                analysis_id="run-002",
                repos=[
                    {"owner": "org", "repo": "good", "ref": "main"},
                    {"owner": "org", "repo": "bad", "ref": "main"},
                ],
                org_id=1,
            )

        assert "org/good" in ctx.sessions
        assert "org/bad" not in ctx.sessions

    @pytest.mark.asyncio
    async def test_create_analysis_context_registers_context(self):
        """Created context is stored and retrievable via get_context()."""
        mock_session = _make_mock_session("org/repo")
        mock_svc = MagicMock()
        mock_svc.init_repo_session = AsyncMock(return_value=mock_session)

        manager = VFSSessionManager()
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            await manager.create_analysis_context(
                analysis_id="run-store",
                repos=[{"owner": "org", "repo": "repo", "ref": "main"}],
                org_id=1,
            )

        assert manager.get_context("run-store") is not None

    @pytest.mark.asyncio
    async def test_create_context_default_ref(self):
        """Uses HEAD when no ref provided."""
        mock_session = _make_mock_session("org/repo")
        mock_svc = MagicMock()
        mock_svc.init_repo_session = AsyncMock(return_value=mock_session)

        manager = VFSSessionManager()
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            await manager.create_analysis_context(
                analysis_id="run-head",
                repos=[{"owner": "org", "repo": "repo"}],  # no 'ref' key
                org_id=1,
            )

        call_kwargs = mock_svc.init_repo_session.call_args.kwargs
        assert call_kwargs["ref"] == "HEAD"


class TestVFSSessionManagerGetContext:
    def test_get_context(self, manager):
        """Retrieves context by analysis_id."""
        ctx = VFSAnalysisContext(analysis_id="run-get")
        manager._contexts["run-get"] = ctx
        assert manager.get_context("run-get") is ctx

    def test_get_context_missing(self, manager):
        """Returns None for unknown analysis_id."""
        assert manager.get_context("nonexistent-run") is None

    def test_cleanup_context(self, manager):
        """Removes context from registry."""
        ctx = VFSAnalysisContext(analysis_id="run-clean")
        manager._contexts["run-clean"] = ctx
        manager.cleanup_context("run-clean")
        assert manager.get_context("run-clean") is None

    def test_cleanup_context_noop_if_missing(self, manager):
        """cleanup_context does not raise for unknown analysis_id."""
        manager.cleanup_context("does-not-exist")  # should not raise


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------


class TestGetVfsSessionManagerSingleton:
    def test_singleton(self):
        """get_vfs_session_manager() returns the same instance."""
        import project_analysis.vfs_session as module

        original = module._instance
        module._instance = None
        try:
            a = get_vfs_session_manager()
            b = get_vfs_session_manager()
            assert a is b
            assert isinstance(a, VFSSessionManager)
        finally:
            module._instance = original

    def test_singleton_is_vfs_session_manager(self):
        """The singleton is a VFSSessionManager instance."""
        import project_analysis.vfs_session as module

        original = module._instance
        module._instance = None
        try:
            mgr = get_vfs_session_manager()
            assert isinstance(mgr, VFSSessionManager)
        finally:
            module._instance = original
