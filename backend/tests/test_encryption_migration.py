"""Tests for migration 037 — idempotent token encryption and encryption utils."""

from __future__ import annotations

import importlib
import importlib.util
import os

import pytest


class TestTryDecryptValue:
    def test_plaintext_passthrough(self):
        """try_decrypt_value returns plaintext unchanged when no fernet key."""
        from utils.encryption import try_decrypt_value

        assert try_decrypt_value("plaintext") == "plaintext"

    def test_empty_string_returns_empty(self):
        """try_decrypt_value("") returns ""."""
        from utils.encryption import try_decrypt_value

        assert try_decrypt_value("") == ""

    def test_none_returns_none(self):
        """try_decrypt_value(None) returns None."""
        from utils.encryption import try_decrypt_value

        assert try_decrypt_value(None) is None

    def test_roundtrip_with_valid_key(self):
        """Encrypt then decrypt round-trips correctly."""
        from cryptography.fernet import Fernet

        key = Fernet.generate_key().decode()
        with pytest.MonkeyPatch().context() as mp:
            mp.setenv("ENCRYPTION_KEY", key)
            import utils.encryption as enc_mod

            importlib.reload(enc_mod)

            plaintext = "secret_token_abc123"
            encrypted = enc_mod.encrypt_value(plaintext)
            assert encrypted != plaintext
            assert enc_mod.try_decrypt_value(encrypted) == plaintext

        # Restore module state to the test-suite key set in conftest.
        importlib.reload(enc_mod)

    def test_try_decrypt_non_encrypted_is_noop(self):
        """try_decrypt_value returns unmodified plaintext it cannot decrypt."""
        from cryptography.fernet import Fernet

        key = Fernet.generate_key().decode()
        with pytest.MonkeyPatch().context() as mp:
            mp.setenv("ENCRYPTION_KEY", key)
            import utils.encryption as enc_mod

            importlib.reload(enc_mod)
            assert enc_mod.try_decrypt_value("not_a_fernet_token") == ("not_a_fernet_token")

        importlib.reload(enc_mod)


class TestIsEncrypted:
    def test_false_for_plaintext(self):
        """is_encrypted returns False for plain strings."""
        from utils.encryption import is_encrypted

        assert is_encrypted("plaintext") is False

    def test_false_for_empty(self):
        """is_encrypted returns False for empty string."""
        from utils.encryption import is_encrypted

        assert is_encrypted("") is False

    def test_true_for_fernet_token(self):
        """is_encrypted returns True for a valid Fernet-encrypted value."""
        from cryptography.fernet import Fernet

        key = Fernet.generate_key().decode()
        with pytest.MonkeyPatch().context() as mp:
            mp.setenv("ENCRYPTION_KEY", key)
            import utils.encryption as enc_mod

            importlib.reload(enc_mod)

            enc = enc_mod.encrypt_value("hello")
            assert enc_mod.is_encrypted(enc) is True
            assert enc_mod.is_encrypted("plaintext") is False

        importlib.reload(enc_mod)


class TestEncryptValue:
    def test_encrypt_returns_different_string(self):
        """encrypt_value should return a token distinct from the plaintext."""
        from cryptography.fernet import Fernet

        key = Fernet.generate_key().decode()
        with pytest.MonkeyPatch().context() as mp:
            mp.setenv("ENCRYPTION_KEY", key)
            import utils.encryption as enc_mod

            importlib.reload(enc_mod)
            enc = enc_mod.encrypt_value("my_secret")
            assert enc != "my_secret"
            assert len(enc) > 10

        importlib.reload(enc_mod)

    def test_encrypt_empty_returns_empty(self):
        """encrypt_value("") returns "" without error."""
        from utils.encryption import encrypt_value

        assert encrypt_value("") == ""


class TestMigration037Helpers:
    """Light-touch tests for the Alembic migration helpers.

    Loads the migration file directly — no DB required.
    """

    def _load_migration(self):
        migration_path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "alembic",
            "versions",
            "037_encrypt_plugin_tokens.py",
        )
        spec = importlib.util.spec_from_file_location("migration_037", migration_path)
        if spec is None:
            pytest.skip("Migration file 037 not found")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_migration_file_importable(self):
        """The migration module can be loaded without errors."""
        mod = self._load_migration()
        assert mod is not None

    def test_get_fernet_returns_none_when_no_key(self):
        """_get_fernet() returns None when ENCRYPTION_KEY is absent/empty."""
        mod = self._load_migration()
        if not hasattr(mod, "_get_fernet"):
            pytest.skip("Migration has no _get_fernet helper")

        with pytest.MonkeyPatch().context() as mp:
            mp.setenv("ENCRYPTION_KEY", "")
            fernet = mod._get_fernet()
        assert fernet is None

    def test_get_fernet_returns_instance_with_valid_key(self):
        """_get_fernet() returns a Fernet instance when ENCRYPTION_KEY is set."""
        from cryptography.fernet import Fernet

        mod = self._load_migration()
        if not hasattr(mod, "_get_fernet"):
            pytest.skip("Migration has no _get_fernet helper")

        key = Fernet.generate_key().decode()
        with pytest.MonkeyPatch().context() as mp:
            mp.setenv("ENCRYPTION_KEY", key)
            fernet = mod._get_fernet()
        assert fernet is not None
