"""Spec §9.5 — deterministic SCA v3 modules must not import any LLM."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCA_DIR = _REPO_ROOT / "services" / "sca"

_FORBIDDEN_PREFIXES = (
    "ai_engine.sca_intelligence",
    "ai_engine",
    "claude_agent_sdk",
    "anthropic",
    "openai",
    "google.generativeai",
)

_TARGETS = [
    _SCA_DIR / "transitive.py",
    _SCA_DIR / "exploitability.py",
    _SCA_DIR / "reachability" / "__init__.py",
    _SCA_DIR / "reachability" / "analyzer.py",
    _SCA_DIR / "reachability" / "javascript.py",
    _SCA_DIR / "reachability" / "python.py",
    _SCA_DIR / "reachability" / "patterns.py",
]


def _imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                out.append(node.module)
    return out


@pytest.mark.parametrize("module_path", _TARGETS, ids=lambda p: p.name)
def test_v3_module_has_no_llm_imports(module_path: Path):
    assert module_path.is_file(), f"missing source file: {module_path}"
    for module in _imported_modules(module_path):
        for forbidden in _FORBIDDEN_PREFIXES:
            assert not module.startswith(forbidden), f"{module_path.name} imports forbidden LLM module {module!r}"
