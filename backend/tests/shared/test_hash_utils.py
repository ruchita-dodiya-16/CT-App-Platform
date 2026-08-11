"""Tests for shared.hash_utils."""

from shared.hash_utils import deterministic_hash, hmac_sha256, sha256, verify_hmac


class TestSha256:
    def test_string(self):
        h = sha256("hello")
        assert len(h) == 64
        assert h == sha256("hello")

    def test_bytes(self):
        assert sha256(b"hello") == sha256("hello")


class TestHmac:
    def test_produce(self):
        sig = hmac_sha256("key", "msg")
        assert len(sig) == 64

    def test_verify_valid(self):
        sig = hmac_sha256("key", "msg")
        assert verify_hmac("key", "msg", sig)

    def test_verify_invalid(self):
        assert not verify_hmac("key", "msg", "bad_sig")


class TestDeterministicHash:
    def test_same_object(self):
        obj = {"b": 2, "a": 1}
        assert deterministic_hash(obj) == deterministic_hash({"a": 1, "b": 2})

    def test_different_object(self):
        assert deterministic_hash({"a": 1}) != deterministic_hash({"a": 2})
