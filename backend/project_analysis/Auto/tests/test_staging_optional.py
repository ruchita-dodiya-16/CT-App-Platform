"""Skipped staging test templates for GitHub integration and PR operations.

ALL tests in this file are skipped by default. They require:
- Platform GitHub App installed for a test org
- Dedicated test repository (e.g. org/autofix-test-repo)
- Test org_id available via platform test fixtures

These serve as runnable scaffolds for staging/integration environments.
"""

from __future__ import annotations

import pytest


@pytest.mark.skip(reason="Requires platform GitHub integration and dedicated test repository. See docstring.")
class TestStagingGitHubReadOnly:
    """Optional staging tests for GitHub integration.

    Prerequisites (not automated):
    - Platform GitHub App installed for a test org
    - Dedicated test repository (e.g. org/autofix-test-repo)
    - Test org_id available via platform test fixtures

    These tests are read-only and safe to run against a test repo.
    They use the platform's existing VCSIntegrationService, not manual tokens.
    """

    def test_resolve_credentials(self):
        """Verify that platform credential resolution succeeds for the test org."""
        ...

    def test_read_repo_metadata(self):
        """Verify that basic repo metadata (name, default branch) can be read."""
        ...

    def test_read_default_branch(self):
        """Verify the default branch name can be retrieved."""
        ...

    def test_prepare_pr_metadata_without_creating(self):
        """Verify PR metadata (title, body) can be assembled without opening a real PR."""
        ...


@pytest.mark.skip(reason="Requires dedicated test repository with staging-safe convention.")
class TestStagingPROperations:
    """Optional PR operation tests. Destructive — only for dedicated test repos.

    These tests create and close PRs on a real repository. They MUST only
    run against repos following the ``autofix-test-*`` naming convention.
    """

    def test_create_pr_on_test_repo(self):
        """Create a staging PR on the test repo and verify it appears."""
        ...

    def test_pr_idempotency_on_test_repo(self):
        """Creating the same PR branch twice returns the existing PR instead of a duplicate."""
        ...

    def test_read_check_data_from_test_pr(self):
        """Read CI check-run data from a known test PR."""
        ...

    def test_watchdog_dry_run_against_test_pr(self):
        """Run watchdog in dry-run mode against a test PR and verify no mutations."""
        ...
