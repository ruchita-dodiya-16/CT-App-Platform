"""TC-X-01: Engine must be adapter-blind. AST-based check on engine.py."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ENGINE_PATH = Path(__file__).resolve().parents[3] / "services" / "sca" / "engine.py"

FORBIDDEN_PREFIXES = (
    "tasks.pr_analysis_tasks",
    "services.chat_integration_service",
    "celery_app",
    "tasks.chainable_task",
    "integrations.github",
)


def test_engine_does_not_import_adapters() -> None:
    """The engine must not import adapters, GitHub clients, Celery, or PR-pipeline code.

    Implementation: parse the AST of engine.py and inspect every Import / ImportFrom node.
    """
    source = ENGINE_PATH.read_text("utf-8")
    tree = ast.parse(source)

    imported_modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported_modules.append(node.module)

    for module in imported_modules:
        for forbidden in FORBIDDEN_PREFIXES:
            assert not module.startswith(forbidden), (
                f"engine.py must not import {module!r} (forbidden prefix {forbidden!r}); "
                f"the engine must remain adapter-blind"
            )
