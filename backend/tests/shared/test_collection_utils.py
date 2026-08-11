"""Tests for shared.collection_utils."""

from shared.collection_utils import chunk, deduplicate, deep_merge_dicts, flatten, omit, pick


class TestDeepMergeDicts:
    def test_nested(self):
        result = deep_merge_dicts({"a": {"b": 1}}, {"a": {"c": 2}})
        assert result == {"a": {"b": 1, "c": 2}}


class TestChunk:
    def test_even(self):
        assert chunk([1, 2, 3, 4], 2) == [[1, 2], [3, 4]]

    def test_uneven(self):
        assert chunk([1, 2, 3], 2) == [[1, 2], [3]]

    def test_empty(self):
        assert chunk([], 5) == []


class TestFlatten:
    def test_basic(self):
        assert flatten([[1, 2], [3], [4, 5]]) == [1, 2, 3, 4, 5]


class TestDeduplicate:
    def test_strings(self):
        assert deduplicate(["a", "b", "a", "c"]) == ["a", "b", "c"]

    def test_ints(self):
        assert deduplicate([1, 2, 1, 3]) == [1, 2, 3]


class TestPickOmit:
    def test_pick(self):
        assert pick({"a": 1, "b": 2, "c": 3}, ["a", "c"]) == {"a": 1, "c": 3}

    def test_omit(self):
        assert omit({"a": 1, "b": 2, "c": 3}, ["b"]) == {"a": 1, "c": 3}
