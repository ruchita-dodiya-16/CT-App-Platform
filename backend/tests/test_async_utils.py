"""Tests for core.async_utils — async wrappers for sync code."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from core.async_utils import async_wrap, run_sync, shutdown_executor


class TestRunSync:
    @pytest.mark.asyncio
    async def test_runs_sync_function_in_executor(self):
        def add(a, b):
            return a + b

        result = await run_sync(add, 3, 7)
        assert result == 10

    @pytest.mark.asyncio
    async def test_propagates_exception(self):
        def fail():
            raise ValueError("sync error")

        with pytest.raises(ValueError, match="sync error"):
            await run_sync(fail)

    @pytest.mark.asyncio
    async def test_supports_kwargs(self):
        def greet(name="world"):
            return f"hello {name}"

        result = await run_sync(greet, name="test")
        assert result == "hello test"


class TestAsyncWrap:
    @pytest.mark.asyncio
    async def test_decorated_function_is_awaitable(self):
        @async_wrap
        def multiply(x, y):
            return x * y

        result = await multiply(4, 5)
        assert result == 20

    @pytest.mark.asyncio
    async def test_preserves_function_name(self):
        @async_wrap
        def original_name():
            pass

        assert original_name.__name__ == "original_name"


class TestShutdownExecutor:
    def test_shutdown_calls_executor_shutdown(self):
        with patch("core.async_utils._executor") as mock_exec:
            shutdown_executor()
            mock_exec.shutdown.assert_called_once_with(wait=True)
