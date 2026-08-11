"""Tests for shared.json_utils."""

import pytest

from shared.json_utils import deep_merge, extract_path, parse_json_object, safe_dump, safe_parse


class TestSafeParse:
    def test_valid_json(self):
        assert safe_parse('{"a": 1}') == {"a": 1}

    def test_invalid_json(self):
        assert safe_parse("not json") is None

    def test_default_on_failure(self):
        assert safe_parse("bad", default={}) == {}

    def test_none_input(self):
        assert safe_parse(None) is None  # type: ignore


class TestSafeDump:
    def test_dict(self):
        result = safe_dump({"a": 1})
        assert '"a": 1' in result

    def test_sort_keys(self):
        result = safe_dump({"b": 2, "a": 1}, sort_keys=True)
        assert result.index('"a"') < result.index('"b"')

    def test_non_serializable_uses_default_str(self):
        result = safe_dump(object())
        assert "<object object" in result


class TestDeepMerge:
    def test_flat_merge(self):
        assert deep_merge({"a": 1}, {"b": 2}) == {"a": 1, "b": 2}

    def test_nested_merge(self):
        base = {"x": {"a": 1, "b": 2}}
        override = {"x": {"b": 3, "c": 4}}
        assert deep_merge(base, override) == {"x": {"a": 1, "b": 3, "c": 4}}

    def test_override_non_dict(self):
        assert deep_merge({"x": 1}, {"x": [2]}) == {"x": [2]}

    def test_no_mutation(self):
        base = {"a": {"b": 1}}
        deep_merge(base, {"a": {"c": 2}})
        assert base == {"a": {"b": 1}}


class TestExtractPath:
    def test_simple(self):
        assert extract_path({"a": 1}, "a") == 1

    def test_nested(self):
        assert extract_path({"a": {"b": {"c": 3}}}, "a.b.c") == 3

    def test_missing(self):
        assert extract_path({"a": 1}, "b") is None

    def test_default(self):
        assert extract_path({}, "x", default="N/A") == "N/A"


class TestParseJsonObject:
    def test_plain_json(self):
        assert parse_json_object('{"key": "value"}') == {"key": "value"}

    def test_fenced_json(self):
        text = '```json\n{"key": "value"}\n```'
        assert parse_json_object(text) == {"key": "value"}

    def test_repeated_fenced_json_returns_first_object(self):
        text = '```json\n{"key": "value"}\n```\n```json\n{"key": "value"}\n```'
        assert parse_json_object(text) == {"key": "value"}

    def test_no_json_raises(self):
        with pytest.raises(ValueError, match="No JSON object"):
            parse_json_object("no json here")
