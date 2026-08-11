"""Tests for shared.retry_utils."""

import asyncio

import pytest

from shared.retry_utils import async_retry, retry


class TestSyncRetry:
    def test_succeeds_immediately(self):
        call_count = 0

        @retry(max_attempts=3, base_delay=0.01)
        def succeeds():
            nonlocal call_count
            call_count += 1
            return "ok"

        assert succeeds() == "ok"
        assert call_count == 1

    def test_retries_then_succeeds(self):
        call_count = 0

        @retry(max_attempts=3, base_delay=0.01, jitter=False)
        def fails_twice():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise ValueError("not yet")
            return "ok"

        assert fails_twice() == "ok"
        assert call_count == 3

    def test_exhausts_retries(self):
        @retry(max_attempts=2, base_delay=0.01, jitter=False)
        def always_fails():
            raise RuntimeError("fail")

        with pytest.raises(RuntimeError, match="fail"):
            always_fails()


class TestAsyncRetry:
    def test_async_succeeds(self):
        call_count = 0

        @async_retry(max_attempts=2, base_delay=0.01)
        async def async_ok():
            nonlocal call_count
            call_count += 1
            return "done"

        result = asyncio.get_event_loop().run_until_complete(async_ok())
        assert result == "done"
        assert call_count == 1
