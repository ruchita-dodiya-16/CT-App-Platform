from pathlib import Path

import pytest
import yaml

from services.mcp_security.errors import KnowledgeLoadError
from services.mcp_security.knowledge.loader import (
    get_all_required_controls,
    get_e8_for,
    get_fp_rules,
    get_peril_config,
    get_question_pack,
    get_required_controls,
    get_triage_tree,
)


def test_loads_all_six_yamls(reload_knowledge):
    assert get_question_pack("S")
    assert get_required_controls(["authn_dependency"])
    assert get_all_required_controls()
    assert get_triage_tree()
    assert get_peril_config()
    assert get_fp_rules()
    assert get_e8_for(letters=["S"])


def test_missing_file_raises(monkeypatch, tmp_path, reload_knowledge):
    monkeypatch.setattr("services.mcp_security.knowledge.loader._HERE", tmp_path)
    with pytest.raises(KnowledgeLoadError):
        get_question_pack("S")


def test_malformed_yaml_raises(monkeypatch, tmp_path, reload_knowledge):
    import shutil

    from services.mcp_security.knowledge.loader import _HERE

    for f in _HERE.glob("*.yaml"):
        shutil.copy(f, tmp_path / f.name)
    file_path = tmp_path / "stride_ai_question_packs.yaml"
    file_path.write_text("invalid: yaml: [")
    monkeypatch.setattr("services.mcp_security.knowledge.loader._HERE", tmp_path)
    with pytest.raises(KnowledgeLoadError) as exc:
        get_question_pack("S")
    assert "Failed to parse" in str(exc.value)


def test_schema_violation_raises(monkeypatch, tmp_path, reload_knowledge):
    import shutil

    from services.mcp_security.knowledge.loader import _HERE

    for f in _HERE.glob("*.yaml"):
        shutil.copy(f, tmp_path / f.name)
    file_path = tmp_path / "peril_scoring.yaml"
    file_path.write_text(yaml.dump({"version": 1, "dimensions": {}}))
    monkeypatch.setattr("services.mcp_security.knowledge.loader._HERE", tmp_path)
    with pytest.raises(KnowledgeLoadError) as exc:
        get_peril_config()
    assert "schema validation failed" in str(exc.value)


def test_version_mismatch_raises(monkeypatch, tmp_path, reload_knowledge):
    import shutil

    from services.mcp_security.knowledge.loader import _HERE

    for f in _HERE.glob("*.yaml"):
        shutil.copy(f, tmp_path / f.name)
    file_path = tmp_path / "peril_scoring.yaml"
    file_path.write_text(yaml.dump({"version": 99, "dimensions": {}}))
    monkeypatch.setattr("services.mcp_security.knowledge.loader._HERE", tmp_path)
    with pytest.raises(KnowledgeLoadError) as exc:
        get_peril_config()
    assert "schema validation failed" in str(exc.value)


def test_get_e8_for_letters_subset(reload_knowledge):
    res = get_e8_for(letters=["E"])
    assert len(res) > 0
    for r in res:
        assert "E" in r.stride_ai_letters
        assert "AUTH-02" != r.check_id
