"""Tests for shared.string_utils."""

from shared.string_utils import mask_secret, slugify, to_camel, to_snake, truncate


class TestSlugify:
    def test_basic(self):
        assert slugify("Hello World") == "hello-world"

    def test_special_chars(self):
        assert slugify("Hello, World!") == "hello-world"

    def test_custom_separator(self):
        assert slugify("Hello World", separator="_") == "hello_world"


class TestTruncate:
    def test_short(self):
        assert truncate("abc", 10) == "abc"

    def test_long(self):
        assert truncate("abcdefghij", 7) == "abcd..."

    def test_exact(self):
        assert truncate("abc", 3) == "abc"


class TestMaskSecret:
    def test_long(self):
        assert mask_secret("sk-abc123xyz") == "••••••••3xyz"

    def test_short(self):
        assert mask_secret("ab", 4) == "••"


class TestCaseConversion:
    def test_to_camel(self):
        assert to_camel("hello_world") == "helloWorld"

    def test_to_snake(self):
        assert to_snake("helloWorld") == "hello_world"

    def test_to_snake_pascal(self):
        assert to_snake("HelloWorld") == "hello_world"
