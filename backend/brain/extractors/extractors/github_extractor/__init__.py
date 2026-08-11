"""github_extractor — extends existing backend GitHub plugin via raw.git fork-emit.

Emits DecisionAtom (PR open/merge), ReviewAtom, MergeAtom, RepoAtom (passthrough),
ThreatAtom (from code-scan / secret-scan / dependabot alerts), DependencyAtom
(from dependabot SBOM diffs).
"""

from extractors.github_extractor.extractor import GitHubExtractor

__all__ = ["GitHubExtractor"]
