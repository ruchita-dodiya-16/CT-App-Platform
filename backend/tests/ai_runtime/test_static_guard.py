"""
Static guard tests: verify that no production source file imports provider SDKs directly.

These tests enforce the architecture rule that all LLM calls must go through
ai_runtime.llm_router or ai_runtime.agent_runtime — never directly through
anthropic, openai, google.generativeai, or the removed claude_agent_sdk.

Exemptions:
  - ai_runtime/ itself (it orchestrates provider calls via LiteLLM)
  - brain/ (the LiteLLM proxy service — it owns provider credentials)
  - tests/ (test helpers may import for mocking)
  - *.md, *.txt, *.yaml (docs/config)
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_BACKEND = _REPO_ROOT / "backend"

# Directories that are explicitly allowed to import provider SDKs
_ALLOWED_DIRS = {
    _BACKEND / "ai_runtime",  # routes through LiteLLM
    _BACKEND / "brain",  # the LiteLLM proxy service
    _BACKEND / "tests",  # tests may mock SDK clients
}

# Absolute import prefixes that must NOT appear in production business logic
_FORBIDDEN_PREFIXES = (
    "claude_agent_sdk",
    "anthropic",
    "openai",
    "google.generativeai",
    "google.ai",
)

# Glob all production Python files (not in exempted dirs)
_ALL_PY_FILES = [
    p
    for p in _BACKEND.rglob("*.py")
    if not any(p.is_relative_to(allowed) for allowed in _ALLOWED_DIRS) and "__pycache__" not in p.parts
]


def _get_imports(path: Path) -> list[str]:
    """Extract top-level module names from all import statements in a Python file."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.append(node.module)
    return names


@pytest.mark.parametrize("py_file", _ALL_PY_FILES, ids=lambda p: str(p.relative_to(_BACKEND)))
def test_no_direct_provider_sdk_imports(py_file: Path) -> None:
    """Production code must not import provider SDKs directly."""
    imports = _get_imports(py_file)
    violations = [
        imp for imp in imports if any(imp == prefix or imp.startswith(prefix + ".") for prefix in _FORBIDDEN_PREFIXES)
    ]
    assert not violations, (
        f"{py_file.relative_to(_BACKEND)} imports forbidden provider SDK(s): {violations}\n"
        "Use ai_runtime.llm_router or ai_runtime.agent_runtime instead."
    )


def test_claude_agent_sdk_removed_from_requirements() -> None:
    """claude-agent-sdk must not be listed as a dependency."""
    requirements = (_BACKEND / "requirements.txt").read_text(encoding="utf-8")
    assert "claude-agent-sdk" not in requirements, (
        "claude-agent-sdk found in requirements.txt — it must be removed as part of the migration."
    )


def test_ai_runtime_package_exists() -> None:
    """ai_runtime package must be present with expected modules."""
    ai_runtime = _BACKEND / "ai_runtime"
    assert ai_runtime.is_dir(), "backend/ai_runtime/ package directory is missing"
    required_modules = [
        "__init__.py",
        "config.py",
        "schemas.py",
        "errors.py",
        "secrets.py",
        "llm_router.py",
        "audit.py",
        "telemetry.py",
        "agent_runtime.py",
        "langgraph_runtime.py",
        "tool_contracts.py",
        "budgets.py",
        "context_window.py",
    ]
    missing = [m for m in required_modules if not (ai_runtime / m).exists()]
    assert not missing, f"ai_runtime package is missing required modules: {missing}"


def test_vfs_tools_registered() -> None:
    """ai_runtime/tools/vfs.py must exist — required for zero-clone project analysis."""
    vfs_tools = _BACKEND / "ai_runtime" / "tools" / "vfs.py"
    assert vfs_tools.is_file(), (
        "backend/ai_runtime/tools/vfs.py is missing. "
        "VFS tools must be registered for zero-clone analysis to produce findings."
    )


def test_quality_gates_module_exists() -> None:
    """project_analysis/quality_gates.py must exist."""
    qg = _BACKEND / "project_analysis" / "quality_gates.py"
    assert qg.is_file(), "backend/project_analysis/quality_gates.py is missing"


def test_pipeline_context_module_exists() -> None:
    """project_analysis/pipeline_context.py must exist."""
    pc = _BACKEND / "project_analysis" / "pipeline_context.py"
    assert pc.is_file(), "backend/project_analysis/pipeline_context.py is missing"


def test_llm_profiles_yaml_exists() -> None:
    """config/llm_profiles.yaml must exist and contain the required aliases."""
    profiles_yaml = _REPO_ROOT / "config" / "llm_profiles.yaml"
    assert profiles_yaml.exists(), "config/llm_profiles.yaml is missing"

    content = profiles_yaml.read_text(encoding="utf-8")
    required_aliases = [
        "agent_reasoner",
        "agent_fast",
        "verifier",
        "patch_generator",
        "context_vision",
        "context_extraction",
        "context_fallback",
        "embedding",
    ]
    missing = [alias for alias in required_aliases if alias not in content]
    assert not missing, f"llm_profiles.yaml is missing required aliases: {missing}"
