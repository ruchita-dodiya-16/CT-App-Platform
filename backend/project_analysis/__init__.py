"""
Project Analysis package.

Isolated backend surface for multi-repository project analysis.
"""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from project_analysis.meta_orchestrator_agent import MetaOrchestratorAgent

__all__ = ["MetaOrchestratorAgent"]


def __getattr__(name: str) -> Any:
    if name == "MetaOrchestratorAgent":
        from project_analysis.meta_orchestrator_agent import MetaOrchestratorAgent

        return MetaOrchestratorAgent
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
