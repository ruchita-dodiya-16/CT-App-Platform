import json
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from services.sca.engine import verify_dependencies
from services.sca.models import DependencyRequest


@pytest.fixture
def sample_packages():
    return [
        DependencyRequest(
            ecosystem="npm",
            name="lodash",
            requested_specifier="4.17.20",
            resolved_version="4.17.20",
            source_file="package.json",
        )
    ]


def test_verify_only_mode(sample_packages):
    """
    SPEC §16 row 13.17
    verify_dependencies(verify_only=True) skips metric emission compared to verify_only=False.
    Both calls must still produce a valid verdict for the same packages.
    Note: verify_only=True may skip EPSS enrichment, so the outputs can legitimately differ
    in data_sources and exploitability details; only metric emission is asserted here.
    """

    def now():
        return datetime(2025, 1, 1, tzinfo=timezone.utc)

    with patch("services.sca.engine.emit_metric") as mock_emit:
        res_false = verify_dependencies(
            org_id=1,
            user_id=1,
            source="mcp",
            install_command=None,
            package_manager="npm",
            packages=sample_packages,
            verify_only=False,
            now=now,
        )
        call_count_false = mock_emit.call_count
        assert call_count_false > 0

    with patch("services.sca.engine.emit_metric") as mock_emit:
        res_true = verify_dependencies(
            org_id=1,
            user_id=1,
            source="mcp",
            install_command=None,
            package_manager="npm",
            packages=sample_packages,
            verify_only=True,
            now=now,
        )
        call_count_true = mock_emit.call_count
        assert call_count_true == 0

    # Both runs must produce a valid verdict with the same high-level outcome
    dump_false = res_false.model_dump(mode="json")
    dump_true = res_true.model_dump(mode="json")
    assert dump_false["verdict"] == dump_true["verdict"]
    assert dump_false["summary"] == dump_true["summary"]
    # Package names and reasons should match regardless of EPSS enrichment
    false_names = {p["name"] for p in dump_false.get("blocked_packages", [])}
    true_names = {p["name"] for p in dump_true.get("blocked_packages", [])}
    assert false_names == true_names
