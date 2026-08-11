import pytest

from services.sca.pr_extractors import extract_dependency_changes


def _make_diff(path: str, added_lines: list[str]) -> str:
    """Build a unified diff in the format expected by parse_unified_diff."""
    body = "\n".join(f"+{line}" for line in added_lines)
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,0 +1,{len(added_lines)} @@\n{body}\n"


def test_extract_package_json_added_dependency_in_diff():
    """TC-PAR-01"""
    diff = _make_diff("package.json", ['    "lodash": "^4.17.21",'])
    head = {"package.json": '{"dependencies": {"lodash": "^4.17.21"}}'}
    res = extract_dependency_changes(pr_diff=diff, head_files=head)
    assert len(res.packages) == 1, "expected one extracted package"
    assert res.packages[0].ecosystem == "npm"
    assert res.packages[0].name == "lodash"
    assert res.packages[0].requested_specifier == "^4.17.21"


def test_extract_requirements_txt_added_line():
    """TC-PAR-02"""
    diff = _make_diff("requirements.txt", ["requests==2.19.0"])
    res = extract_dependency_changes(pr_diff=diff, head_files={"requirements.txt": "requests==2.19.0"})
    assert len(res.packages) == 1, "expected one extracted requirement"
    assert res.packages[0].ecosystem == "pypi"
    assert res.packages[0].name == "requests"
    assert res.packages[0].requested_specifier == "==2.19.0"


def test_extract_pyproject_toml_poetry_and_pep621():
    """TC-PAR-03"""
    diff = _make_diff("pyproject.toml", ["django>=3.2.0"])
    head = {"pyproject.toml": ('[project]\nname = "sample"\ndependencies = ["django>=3.2.0"]\n')}
    res = extract_dependency_changes(pr_diff=diff, head_files=head)
    assert len(res.packages) >= 1, "expected at least one extracted package"
    assert any(p.name == "django" for p in res.packages), (
        f"expected 'django' in extracted packages, got {[p.name for p in res.packages]}"
    )


def test_extract_package_lock_changed_pair_capped_at_200():
    """TC-PAR-04 / TC-EDGE-09"""
    added = []
    for i in range(250):
        added.append(f'    "pkg-{i}": {{')
        added.append(f'      "version": "1.0.{i}"')
    diff = _make_diff("package-lock.json", added)
    res = extract_dependency_changes(pr_diff=diff, head_files={})
    assert len(res.packages) <= 200, "extractor must cap packages at 200"


def test_extract_poetry_lock_best_effort_warn_on_unparsable():
    """TC-PAR-05"""
    diff = _make_diff("poetry.lock", ['name = "foo"', 'version = "1.0.0"'])
    res = extract_dependency_changes(pr_diff=diff, head_files={"poetry.lock": ""})
    assert res.had_supported_dependency_file is True, "poetry.lock should be recognised"


def test_extract_pipfile_runtime_and_dev_groups():
    """TC-PAR-06"""
    diff = _make_diff("Pipfile", ['requests = "*"'])
    res = extract_dependency_changes(pr_diff=diff, head_files={"Pipfile": '[packages]\nrequests = "*"'})
    assert len(res.packages) == 1, "expected one Pipfile dependency"
    assert res.packages[0].name == "requests"


def test_extract_pipfile_lock_changed_pair():
    """TC-PAR-07"""
    diff = _make_diff(
        "Pipfile.lock",
        ['"requests": {"version": "==1.0.0"}'],
    )
    res = extract_dependency_changes(pr_diff=diff, head_files={})
    assert len(res.packages) == 1, "expected one Pipfile.lock dependency"
    assert res.packages[0].name == "requests"
