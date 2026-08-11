"""Pure-logic tests for ``services.governance.advisory_verify``.

These cover the score / verdict / status decision functions, which run with
no DB or Brain involvement. Database-touching paths are exercised by the
existing route-level tests once the full test infra is available.
"""

from __future__ import annotations

from types import SimpleNamespace

from services.governance.advisory_verify import (
    _coerce_score,
    _decide_status,
    _status_description,
    _verdict_from,
)
from database.models.governance_models import VerificationAdvisoryVerdict


def test_coerce_score_handles_pct_and_unit_scale():
    assert _coerce_score({"score": 78}) == 78
    assert _coerce_score({"score": 0.78}) == 78
    assert _coerce_score({"verdict_score": 91.5}) == 92
    assert _coerce_score({"verdict": {"score": 0.5}}) == 50
    assert _coerce_score({"score": "abc"}) is None
    assert _coerce_score({}) is None


def test_verdict_from_textual_verdict_wins():
    payload = {"verdict": "BLOCK", "score": 90}
    assert _verdict_from(payload, 90) == VerificationAdvisoryVerdict.BLOCK.value
    payload = {"verdict": {"label": "pass"}}
    assert _verdict_from(payload, 50) == VerificationAdvisoryVerdict.PASS.value


def test_verdict_from_score_buckets():
    assert _verdict_from({}, 85) == VerificationAdvisoryVerdict.PASS.value
    assert _verdict_from({}, 60) == VerificationAdvisoryVerdict.WARN.value
    assert _verdict_from({}, 20) == VerificationAdvisoryVerdict.BLOCK.value
    assert _verdict_from({}, None) == VerificationAdvisoryVerdict.UNKNOWN.value


def test_decide_status_advisory_default_is_neutral():
    config = SimpleNamespace(
        verification_blocking_enabled=False,
        verification_block_threshold=50,
    )
    assert _decide_status(75, VerificationAdvisoryVerdict.WARN.value, config) == "neutral"
    assert _decide_status(20, VerificationAdvisoryVerdict.BLOCK.value, config) == "neutral"


def test_decide_status_blocks_when_flag_on_and_below_threshold():
    config = SimpleNamespace(
        verification_blocking_enabled=True,
        verification_block_threshold=70,
    )
    assert _decide_status(95, VerificationAdvisoryVerdict.PASS.value, config) == "success"
    assert _decide_status(60, VerificationAdvisoryVerdict.WARN.value, config) == "failure"
    assert _decide_status(80, VerificationAdvisoryVerdict.WARN.value, config) == "neutral"
    assert _decide_status(40, VerificationAdvisoryVerdict.BLOCK.value, config) == "failure"


def test_status_description_includes_score_when_available():
    assert _status_description(VerificationAdvisoryVerdict.PASS.value, 90) == "AI advisory: PASS (score 90)"
    assert _status_description(VerificationAdvisoryVerdict.WARN.value, None) == "AI advisory: WARN (no score)"
