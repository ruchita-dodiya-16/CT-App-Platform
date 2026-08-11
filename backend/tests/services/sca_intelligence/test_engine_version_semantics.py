import pytest

from services.sca.models import ResultMetadata


def test_engine_version_semantics():
    """
    SPEC §16 row 13.11
    When AI fields are unset -> engine_version="sca-v1".
    When any augmentation attached -> engine_version="sca-v2.5".
    """
    meta = ResultMetadata(checked_at="2026-05-04T12:00:00Z")
    assert meta.engine_version == "sca-v1"
