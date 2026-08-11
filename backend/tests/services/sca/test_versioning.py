import pytest

from services.sca.versioning import normalize_name, parse_specifier, select_safer_version


def test_normalize_name_npm():
    assert normalize_name(ecosystem="npm", name="Lodash") == "lodash"
    assert normalize_name(ecosystem="npm", name="@Scope/Package") == "@scope/package"


def test_normalize_name_pypi():
    assert normalize_name(ecosystem="pypi", name="Django-REST-framework") == "django-rest-framework"
    assert normalize_name(ecosystem="pypi", name="requests") == "requests"


def test_parse_specifier_exact():
    parsed = parse_specifier(ecosystem="npm", specifier="1.2.3")
    assert parsed.kind == "exact"
    assert parsed.exact_version == "1.2.3"


def test_parse_specifier_range():
    parsed = parse_specifier(ecosystem="npm", specifier="^1.2.3")
    assert parsed.kind == "range"


def test_parse_specifier_unpinned():
    parsed = parse_specifier(ecosystem="npm", specifier="*")
    assert parsed.kind == "unpinned"


def test_select_safer_version():
    fixed = ["1.2.4", "2.0.0"]
    avail = ["1.2.3", "1.2.4", "2.0.0"]
    # TC-HP - select_safer_version logic
    assert (
        select_safer_version(ecosystem="npm", current_specifier="1.2.3", fixed_versions=fixed, available_versions=avail)
        == "1.2.4"
    )
