"""VFS Session Manager — per-analysis-run virtual filesystem sessions.

Manages the lifecycle of VFS sessions for analysis runs:
- Created at job start (replaces the git-clone step).
- Stores ``RepoSession`` handles (one per repo) keyed by full_name.
- Passed to agents as a ``VFSAnalysisContext`` via context injection.
- Cleaned up when analysis completes (evicts Redis cache entries).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class VFSAnalysisContext:
    """Holds all RepoSessions for a single analysis run."""

    analysis_id: str
    sessions: Dict[str, Any] = field(default_factory=dict)  # full_name -> RepoSession

    def get_session(self, full_name: str) -> Optional[Any]:
        """Return the RepoSession for *full_name*, or None if not found."""
        return self.sessions.get(full_name)

    def list_repos(self) -> List[str]:
        """Return all full_names registered in this context."""
        return list(self.sessions.keys())

    def to_repo_context_list(self) -> List[Dict[str, Any]]:
        """Serialize sessions to the ``cloned_repos``-compatible payload.

        Shape:
            {"full_name": ..., "vfs_session_id": ..., "ref": ..., "owner": ..., "repo": ...}
        """
        result = []
        for full_name, session in self.sessions.items():
            result.append(
                {
                    "full_name": full_name,
                    "vfs_session_id": session.session_id,
                    "ref": session.ref,
                    "owner": session.owner,
                    "repo": session.repo,
                }
            )
        return result


class VFSSessionManager:
    """Process-global registry of VFSAnalysisContext objects.

    Analysis tasks create a context at job start and register it here so
    that VFS tools can look it up by ``analysis_id`` during agent execution.
    """

    def __init__(self) -> None:
        self._contexts: Dict[str, VFSAnalysisContext] = {}

    async def create_analysis_context(
        self,
        analysis_id: str,
        repos: List[Dict[str, Any]],
        org_id: int,
        provider: str = "github",
    ) -> VFSAnalysisContext:
        """Initialise one RepoSession per repo and register the context.

        Args:
            analysis_id: Unique identifier for the analysis run.
            repos: List of ``{"owner": ..., "repo": ..., "ref": ...}`` dicts.
            org_id: Organisation ID used for VCS token lookup.
            provider: VCS provider slug (e.g. ``"github"``).

        Returns:
            A ``VFSAnalysisContext`` populated with successfully initialised sessions.
            Repos that fail to initialise are logged and skipped.
        """
        from services.vcs_content_service import get_vcs_content_service

        svc = get_vcs_content_service()
        context = VFSAnalysisContext(analysis_id=analysis_id)

        for repo_spec in repos:
            owner = repo_spec["owner"]
            repo = repo_spec["repo"]
            ref = repo_spec.get("ref", "HEAD")
            full_name = f"{owner}/{repo}"
            try:
                session = await svc.init_repo_session(
                    org_id=org_id,
                    owner=owner,
                    repo=repo,
                    ref=ref,
                    provider=provider,
                )
                context.sessions[full_name] = session
                logger.info("VFSSessionManager: initialised session for %s@%s", full_name, ref)
            except Exception as exc:
                logger.warning("VFSSessionManager: failed to init session for %s — %s", full_name, exc)

        self._contexts[analysis_id] = context
        return context

    def get_context(self, analysis_id: str) -> Optional[VFSAnalysisContext]:
        """Return the context for *analysis_id*, or None if not found."""
        return self._contexts.get(analysis_id)

    def cleanup_context(self, analysis_id: str) -> None:
        """Remove a context from the registry (cache eviction happens via TTL)."""
        self._contexts.pop(analysis_id, None)
        logger.debug("VFSSessionManager: cleaned up context %s", analysis_id)


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_instance: Optional[VFSSessionManager] = None


def get_vfs_session_manager() -> VFSSessionManager:
    """Return the process-global VFSSessionManager singleton."""
    global _instance
    if _instance is None:
        _instance = VFSSessionManager()
    return _instance
