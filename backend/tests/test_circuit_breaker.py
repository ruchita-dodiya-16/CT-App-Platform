"""Tests for core.circuit_breaker module."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import time
from unittest.mock import patch

import pytest

from core.circuit_breaker import CircuitBreaker, CircuitOpenError, CircuitState


class TestCircuitBreakerStates:
    def test_starts_closed(self):
        cb = CircuitBreaker("test", failure_threshold=3, recovery_timeout=1)
        assert cb.state == CircuitState.CLOSED
        assert cb.can_execute() is True

    def test_opens_after_threshold(self):
        cb = CircuitBreaker("test", failure_threshold=3, recovery_timeout=10)
        for _ in range(3):
            cb.record_failure()
        assert cb.state == CircuitState.OPEN
        assert cb.can_execute() is False

    def test_stays_closed_below_threshold(self):
        cb = CircuitBreaker("test", failure_threshold=3)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == CircuitState.CLOSED

    def test_transitions_to_half_open(self):
        cb = CircuitBreaker("test", failure_threshold=2, recovery_timeout=1)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == CircuitState.OPEN
        time.sleep(1.1)
        assert cb.state == CircuitState.HALF_OPEN
        assert cb.can_execute() is True

    def test_half_open_to_closed_on_successes(self):
        cb = CircuitBreaker("test", failure_threshold=2, recovery_timeout=1, half_open_requests=2)
        cb.record_failure()
        cb.record_failure()
        time.sleep(1.1)
        assert cb.state == CircuitState.HALF_OPEN
        cb.record_success()
        cb.record_success()
        assert cb.state == CircuitState.CLOSED

    def test_half_open_to_open_on_failure(self):
        cb = CircuitBreaker("test", failure_threshold=2, recovery_timeout=1)
        cb.record_failure()
        cb.record_failure()
        time.sleep(1.1)
        _ = cb.state  # trigger transition to HALF_OPEN
        cb.record_failure()
        assert cb.state == CircuitState.OPEN

    def test_success_resets_failure_count_in_closed(self):
        cb = CircuitBreaker("test", failure_threshold=3)
        cb.record_failure()
        cb.record_failure()
        cb.record_success()
        cb.record_failure()
        cb.record_failure()
        assert cb.state == CircuitState.CLOSED

    def test_reset(self):
        cb = CircuitBreaker("test", failure_threshold=2, recovery_timeout=60)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == CircuitState.OPEN
        cb.reset()
        assert cb.state == CircuitState.CLOSED
        assert cb.can_execute() is True


class TestCircuitBreakerDecorator:
    def test_decorator_passes_through(self):
        cb = CircuitBreaker("test", failure_threshold=3)

        @cb
        def ok():
            return "result"

        assert ok() == "result"

    def test_decorator_raises_when_open(self):
        cb = CircuitBreaker("test", failure_threshold=1)
        cb.record_failure()

        @cb
        def fn():
            return "nope"

        with pytest.raises(CircuitOpenError):
            fn()

    def test_decorator_records_failure(self):
        cb = CircuitBreaker("test", failure_threshold=5)

        @cb
        def boom():
            raise RuntimeError("fail")

        with pytest.raises(RuntimeError):
            boom()
        assert cb._failure_count == 1


class TestCircuitBreakerStats:
    def test_stats_keys(self):
        cb = CircuitBreaker("api")
        s = cb.stats()
        assert s["name"] == "api"
        assert s["state"] == "closed"
        assert "failure_count" in s
        assert "success_count" in s
