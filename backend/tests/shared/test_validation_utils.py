"""Tests for shared.validation_utils."""

from shared.validation_utils import clamp, is_non_empty_string, is_valid_email, is_valid_url, require_fields


class TestEmail:
    def test_valid(self):
        assert is_valid_email("user@example.com")

    def test_invalid(self):
        assert not is_valid_email("not-an-email")


class TestUrl:
    def test_valid_http(self):
        assert is_valid_url("http://example.com")

    def test_valid_https(self):
        assert is_valid_url("https://example.com/path")

    def test_invalid(self):
        assert not is_valid_url("ftp://example.com")


class TestRequireFields:
    def test_all_present(self):
        assert require_fields({"a": 1, "b": 2}, ["a", "b"]) == []

    def test_missing(self):
        assert require_fields({"a": 1}, ["a", "b"]) == ["b"]

    def test_none_value(self):
        assert require_fields({"a": None}, ["a"]) == ["a"]


class TestClamp:
    def test_in_range(self):
        assert clamp(5, 1, 10) == 5

    def test_below(self):
        assert clamp(-1, 0, 10) == 0

    def test_above(self):
        assert clamp(15, 0, 10) == 10


class TestIsNonEmptyString:
    def test_valid(self):
        assert is_non_empty_string("hello")

    def test_empty(self):
        assert not is_non_empty_string("")

    def test_whitespace(self):
        assert not is_non_empty_string("   ")

    def test_non_string(self):
        assert not is_non_empty_string(123)
