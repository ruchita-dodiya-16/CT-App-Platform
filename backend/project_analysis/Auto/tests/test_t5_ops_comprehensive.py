"""Additional T5 Enterprise Ops Pack tests — thread safety, cardinality, idempotency, edge cases."""

from __future__ import annotations

import threading
from pathlib import Path
from unittest.mock import MagicMock

from project_analysis.Auto.ops.health import get_github_apply_health
from project_analysis.Auto.ops.logging import _emit, log_error, log_event
from project_analysis.Auto.ops.metrics import AutoFixMetrics
from project_analysis.Auto.ops.redaction import redact_secrets, safe_error_message

# ── Metrics thread safety ────────────────────────────────────────────


class TestMetricsThreadSafety:
    def test_concurrent_counter_increments(self):
        m = AutoFixMetrics()
        barrier = threading.Barrier(10)

        def _inc():
            barrier.wait()
            for _ in range(100):
                m.increment_counter("race_counter")

        threads = [threading.Thread(target=_inc) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        snap = m.get_snapshot()
        assert snap["counters"]["race_counter"] == 1000.0

    def test_concurrent_duration_observations(self):
        m = AutoFixMetrics()
        barrier = threading.Barrier(10)

        def _obs(thread_id: int):
            barrier.wait()
            for i in range(50):
                m.observe_duration("race_dur", float(thread_id * 1000 + i))

        threads = [threading.Thread(target=_obs, args=(tid,)) for tid in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        snap = m.get_snapshot()
        assert snap["durations"]["race_dur"]["count"] == 500


# ── Metrics cardinality boundary ─────────────────────────────────────


class TestMetricsCardinality:
    def test_50th_unique_label_succeeds(self):
        m = AutoFixMetrics()
        for i in range(50):
            m.increment_counter("card", labels={"tier": f"v{i}"})
        snap = m.get_snapshot()
        assert len([k for k in snap["counters"] if k.startswith("card{")]) == 50

    def test_51st_unique_label_rejected(self):
        m = AutoFixMetrics()
        for i in range(50):
            m.increment_counter("card2", labels={"tier": f"v{i}"})
        m.increment_counter("card2", labels={"tier": "v50_overflow"})
        snap = m.get_snapshot()
        overflow_keys = [k for k in snap["counters"] if "v50_overflow" in k]
        assert overflow_keys == []


# ── Redaction idempotent ─────────────────────────────────────────────


class TestRedactionIdempotent:
    def test_double_redact_does_not_corrupt(self):
        secret_text = "Bearer ghs_abc123def456 and api_key=sk_live_foo"
        once = redact_secrets(secret_text)
        twice = redact_secrets(once)
        assert twice == once
        assert "ghs_abc123def456" not in twice
        assert "sk_live_foo" not in twice

    def test_non_secret_unchanged_on_second_pass(self):
        clean = "This is a perfectly normal log message with no secrets at all."
        first = redact_secrets(clean)
        second = redact_secrets(first)
        assert first == clean
        assert second == clean


# ── safe_error_message edge cases ────────────────────────────────────


class TestSafeErrorMessageEdge:
    def test_exception_with_no_args(self):
        exc = RuntimeError()
        result = safe_error_message(exc)
        assert "RuntimeError" in result
        assert isinstance(result, str)

    def test_non_exception_like_error(self):
        class WeirdError(BaseException):
            def __str__(self):
                raise TypeError("broken __str__")

        exc = WeirdError()
        result = safe_error_message(exc)
        assert isinstance(result, str)
        assert result == "UnknownError"


# ── OPS_GUIDE.md existence ───────────────────────────────────────────


class TestOpsGuide:
    _ops_guide = Path(__file__).resolve().parent.parent / "OPS_GUIDE.md"

    def test_ops_guide_exists(self):
        assert self._ops_guide.is_file(), f"OPS_GUIDE.md not found at {self._ops_guide}"

    def test_ops_guide_contains_no_real_secrets(self):
        content = self._ops_guide.read_text(encoding="utf-8")
        lines = content.splitlines()
        in_code_block = False
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("```"):
                in_code_block = not in_code_block
                continue
            if in_code_block:
                continue
            for pattern in ("ghs_", "ghp_", "sk_live_"):
                assert pattern not in line, f"OPS_GUIDE.md contains '{pattern}' outside a code block: {line!r}"


# ── Health with missing modules ──────────────────────────────────────


class TestHealthMissingModules:
    def test_ingest_health_graceful_when_parsers_import_fails(self, monkeypatch):
        import project_analysis.Auto.ops.health as health_mod

        original = health_mod.get_ingest_health

        def _patched():
            import builtins

            real_import = builtins.__import__

            def _fake_import(name, *args, **kwargs):
                if "parsers" in name:
                    raise ImportError("simulated missing parsers")
                return real_import(name, *args, **kwargs)

            monkeypatch.setattr(builtins, "__import__", _fake_import)
            try:
                return original()
            finally:
                monkeypatch.setattr(builtins, "__import__", real_import)

        result = _patched()
        assert result["status"] == "ok"
        assert isinstance(result["parser_count"], int)

    def test_github_apply_health_without_vcs_service(self):
        result = get_github_apply_health()
        assert result["status"] == "ok"
        assert isinstance(result["platform_auth_available"], bool)


# ── Logging edge cases ───────────────────────────────────────────────


class TestLoggingEdgeCases:
    def test_log_event_with_none_extra(self):
        logger = MagicMock()
        log_event(logger, operation="scan", stage="init", status="ok", extra=None)

    def test_log_error_with_base_exception(self):
        logger = MagicMock()
        log_error(logger, operation="run", error=KeyboardInterrupt("user abort"))

    def test_emit_with_broken_logger(self):
        broken = MagicMock()
        broken.info.side_effect = RuntimeError("logger is dead")
        broken.error.side_effect = RuntimeError("logger is dead")
        broken.bind = None
        _emit(broken, "info", "autofix.event", {"stage": "test"})
