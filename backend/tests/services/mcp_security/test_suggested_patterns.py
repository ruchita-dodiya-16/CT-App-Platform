import pytest

from services.mcp_security.suggested_patterns import lookup


def test_lookup_known_control_returns_snippet():
    res = lookup(control_ids=["authn_dependency"])
    assert "Inject the current user" in res


def test_lookup_unknown_control_returns_generic_stub_no_raise():
    res = lookup(control_ids=["unknown_control_xyz"])
    assert "No snippet available for unknown_control_xyz" in res


def test_framework_hint_overrides_default():
    res = lookup(control_ids=["authn_dependency"], framework_hint="fastapi")
    assert "Depends(get_current_user)" in res


def test_lookup_empty_list_returns_empty_string():
    res = lookup(control_ids=[])
    assert res == ""
