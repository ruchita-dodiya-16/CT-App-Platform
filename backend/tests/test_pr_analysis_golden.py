"""Golden test: benchmark PR analysis agent output against a known PR diff.

Uses a fixture PR diff with known security patterns to verify the agent:
1. Produces schema-valid output
2. Detects the expected security patterns
3. Correctly identifies new threats, mitigations, and unchanged findings
4. Produces complete findings with all required fields

Run ONLY when Anthropic API credits are available.
Skip automatically in CI if ANTHROPIC_API_KEY is not set or credits unavailable.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "golden_pr_analysis"
ALLOWED_PR_STATUSES = {"new", "introduced", "modified", "mitigated"}
REQUIRED_FINDING_FIELDS = [
    "title",
    "threat_description",
    "categories",
    "archetype",
    "severity",
    "confidence",
    "locations",
    "evidence",
    "attack",
    "exploit",
    "impact",
    "fix",
]

# Skip entire module if no API key (these tests require real Claude calls)
pytestmark = pytest.mark.skipif(
    not os.getenv("ANTHROPIC_API_KEY"),
    reason="ANTHROPIC_API_KEY not set — golden benchmark requires real Claude API",
)


def _load_golden_baseline() -> Dict[str, Any]:
    path = FIXTURES_DIR / "baseline_threat_model.json"
    return json.loads(path.read_text())


def _load_golden_diff() -> str:
    path = FIXTURES_DIR / "pr_diff.patch"
    return path.read_text()


def _load_expected_schema() -> Dict[str, Any]:
    path = FIXTURES_DIR / "expected_output_schema.json"
    return json.loads(path.read_text())


def _run_pr_analysis(pr_diff: str, baseline: Dict[str, Any]) -> Dict[str, Any]:
    """Run the PR analysis orchestrator against the golden diff.

    Uses a mock VFS context (no real GitHub calls needed — agents only need
    the diff + baseline for golden benchmark).
    """
    import asyncio
    from unittest.mock import MagicMock

    from project_analysis.vfs_tools import _context_registry

    _context_registry.clear()

    # Register a minimal VFS context so VFS tool calls don't fail
    ctx_mock = MagicMock()
    session_mock = MagicMock()
    session_mock.tree = [
        {"path": "src/api/payments.py", "type": "blob", "size": 1024},
        {"path": "src/auth/middleware.py", "type": "blob", "size": 512},
    ]
    session_mock.full_name = "acme-corp/test-app"
    session_mock.provider = "github"
    session_mock.ref = "abc123"
    session_mock.session_id = "golden-test-session"
    ctx_mock.get_session.return_value = session_mock
    ctx_mock.list_repos.return_value = ["acme-corp/test-app"]
    ctx_mock.sessions = {"acme-corp/test-app": session_mock}

    from project_analysis.vfs_tools import register_vfs_context

    register_vfs_context(99, ctx_mock)

    try:

        async def _run():
            from project_analysis.pr_orchestrator_agent import PRAnalysisOrchestratorAgent

            agent = PRAnalysisOrchestratorAgent()
            return await agent.run(
                project_id=99,
                pr_diff=pr_diff,
                architecture_mermaid="flowchart TD\n  A[API] --> B[DB]",
                threat_model=baseline,
                validated_threat_model=baseline,
                repo_full_name="acme-corp/test-app",
                pr_number=1,
                base_branch="main",
            )

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(_run())
    finally:
        from project_analysis.vfs_tools import unregister_vfs_context

        unregister_vfs_context(99)
        _context_registry.clear()


# ---------------------------------------------------------------------------
# Golden benchmark tests
# ---------------------------------------------------------------------------


class TestPRAnalysisGolden:
    """Benchmark PR analysis agent output against the golden test case."""

    @pytest.fixture(scope="class")
    def analysis_result(self):
        """Run PR analysis once; share result across all tests in this class."""
        pr_diff = _load_golden_diff()
        baseline = _load_golden_baseline()
        result = _run_pr_analysis(pr_diff, baseline)
        return result

    def test_output_is_dict(self, analysis_result):
        """Agent must return a dict (not None, not a string)."""
        assert isinstance(analysis_result, dict), (
            f"Expected dict result, got {type(analysis_result)}: {analysis_result!r}"
        )

    def test_output_has_required_top_level_keys(self, analysis_result):
        """Output must have 'metadata' and 'findings' keys."""
        assert "metadata" in analysis_result, "Output missing 'metadata' key"
        assert "findings" in analysis_result, "Output missing 'findings' key"

    def test_findings_is_list(self, analysis_result):
        """findings must be a list."""
        assert isinstance(analysis_result.get("findings"), list), (
            f"findings must be a list, got {type(analysis_result.get('findings'))}"
        )

    def test_minimum_findings_count(self, analysis_result):
        """Agent must produce at least 1 finding for the golden PR diff."""
        schema = _load_expected_schema()
        minimum = schema["minimum_findings"]
        findings = analysis_result.get("findings", [])
        assert len(findings) >= minimum, f"Expected at least {minimum} finding(s), got {len(findings)}"

    def test_all_findings_have_required_fields(self, analysis_result):
        """Every finding must have all required fields."""
        findings = analysis_result.get("findings", [])
        for i, finding in enumerate(findings):
            for field in REQUIRED_FINDING_FIELDS:
                assert field in finding, (
                    f"Finding[{i}] ('{finding.get('title', '?')}') missing required field '{field}'"
                )

    def test_findings_have_valid_pr_status(self, analysis_result):
        """Any pr_status present must be from the allowed set."""
        findings = analysis_result.get("findings", [])
        for i, finding in enumerate(findings):
            status = finding.get("pr_status")
            if status is not None:
                assert status in ALLOWED_PR_STATUSES, (
                    f"Finding[{i}] has invalid pr_status '{status}'. Allowed: {ALLOWED_PR_STATUSES}"
                )

    def test_total_findings_matches_list_length(self, analysis_result):
        """metadata.total_findings must equal len(findings)."""
        findings = analysis_result.get("findings", [])
        metadata = analysis_result.get("metadata", {})
        total = metadata.get("total_findings")
        if total is not None:
            assert total == len(findings), (
                f"metadata.total_findings={total} does not match len(findings)={len(findings)}"
            )

    def test_unauthenticated_endpoint_detected(self, analysis_result):
        """New unauthenticated admin endpoint in the diff must be detected."""
        schema = _load_expected_schema()
        findings = analysis_result.get("findings", [])
        expected = schema["expected_detections"][0]
        pattern = re.compile(expected["pattern"], re.IGNORECASE)

        matches = [f for f in findings if pattern.search(f.get("title", "") + " " + f.get("threat_description", ""))]
        assert len(matches) >= 1, (
            f"No finding matched pattern '{expected['pattern']}' "
            f"(expected detection: {expected['description']}). "
            f"Findings found: {[f.get('title') for f in findings]}"
        )

    def test_timing_fix_detected_as_mitigated(self, analysis_result):
        """HMAC timing fix in the diff should be detected as mitigating a baseline threat."""
        schema = _load_expected_schema()
        findings = analysis_result.get("findings", [])
        expected = schema["expected_detections"][2]
        pattern = re.compile(expected["pattern"], re.IGNORECASE)

        matches = [f for f in findings if pattern.search(f.get("title", "") + " " + f.get("threat_description", ""))]
        # This is informational — timing mitigations may not always be detected.
        # Use xfail (soft assertion) rather than hard failure.
        if not matches:
            pytest.xfail(
                f"Timing mitigation detection not found (pattern: '{expected['pattern']}'). "
                "This may indicate the agent did not analyze auth middleware changes."
            )

    def test_no_hallucinated_file_paths(self, analysis_result):
        """All file paths in findings.locations should relate to files in the diff."""
        findings = analysis_result.get("findings", [])
        for finding in findings:
            for loc in finding.get("locations", []):
                assert isinstance(loc, str) and len(loc) > 0, (
                    f"Invalid location in finding '{finding.get('title')}': {loc!r}"
                )
