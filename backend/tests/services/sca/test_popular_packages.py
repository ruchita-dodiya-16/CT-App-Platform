from __future__ import annotations

import json

from services.sca import popular_packages
from services.sca.popular_packages import load_popular_packages


def test_load_popular_packages_contains_observed_mature_packages():
    packages = load_popular_packages()

    assert "pydantic" in packages["pypi"]
    assert "pytest" in packages["pypi"]
    assert "zod" in packages["npm"]


def test_load_popular_packages_reloads_default_file_when_json_changes(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    package_file = data_dir / "popular_packages.json"
    module_file = tmp_path / "popular_packages.py"
    module_file.write_text("", encoding="utf-8")
    package_file.write_text(json.dumps({"npm": ["old"], "pypi": ["old"]}), encoding="utf-8")
    monkeypatch.setattr(popular_packages, "__file__", str(module_file))
    monkeypatch.setattr(popular_packages, "_POPULAR_PACKAGES", None)
    monkeypatch.setattr(popular_packages, "_POPULAR_PACKAGES_PATH", None)
    monkeypatch.setattr(popular_packages, "_POPULAR_PACKAGES_SIGNATURE", None)

    first = load_popular_packages()
    package_file.write_text(json.dumps({"npm": ["zod", "react"], "pypi": ["pydantic", "pytest"]}), encoding="utf-8")

    second = load_popular_packages()

    assert first == {"npm": ["old"], "pypi": ["old"]}
    assert second == {"npm": ["zod", "react"], "pypi": ["pydantic", "pytest"]}
