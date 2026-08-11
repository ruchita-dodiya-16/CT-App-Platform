"""Tests for shared.logging_utils."""

import json
import logging

from shared.logging_utils import StructuredFormatter, get_logger, log_context


class TestStructuredFormatter:
    def test_json_output(self):
        formatter = StructuredFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="hello %s",
            args=("world",),
            exc_info=None,
        )
        output = formatter.format(record)
        data = json.loads(output)
        assert data["message"] == "hello world"
        assert data["level"] == "INFO"
        assert "ts" in data


class TestGetLogger:
    def test_returns_logger(self):
        log = get_logger("test_logger")
        assert isinstance(log, logging.Logger)


class TestLogContext:
    def test_filters_none(self):
        ctx = log_context(a=1, b=None, c="x")
        assert ctx == {"a": 1, "c": "x"}
