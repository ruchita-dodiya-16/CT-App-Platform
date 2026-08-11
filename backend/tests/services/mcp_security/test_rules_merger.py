import pytest
import yaml

from services.mcp_security.rules_merger import merge


def test_defaults_only_when_no_org_id(cwd_isolated):
    res = merge(org_id=None, project_id=None)
    assert len(res["required_controls"]) > 0


def test_org_overrides_defaults(tmp_workspace):
    org_rules = tmp_workspace / "org_1" / "org_rules.yaml"
    org_rules.parent.mkdir(parents=True, exist_ok=True)
    org_rules.write_text(yaml.dump({"must_use": {"authn_dependency": "custom_auth"}}))
    res = merge(org_id=1, project_id=None)
    assert res["must_use"].get("authn_dependency") == "custom_auth"


def test_project_overrides_org(tmp_workspace):
    org_rules = tmp_workspace / "org_1" / "org_rules.yaml"
    org_rules.parent.mkdir(parents=True, exist_ok=True)
    org_rules.write_text(yaml.dump({"must_use": {"authn_dependency": "custom_auth"}}))
    proj_rules = tmp_workspace / "org_1" / "project_2" / "project_rules.yaml"
    proj_rules.parent.mkdir(parents=True, exist_ok=True)
    proj_rules.write_text(yaml.dump({"must_use": {"authn_dependency": "project_auth"}}))
    res = merge(org_id=1, project_id=2)
    assert res["must_use"].get("authn_dependency") == "project_auth"


def test_missing_files_resilient(tmp_workspace):
    res = merge(org_id=1, project_id=2)
    assert len(res["required_controls"]) > 0
