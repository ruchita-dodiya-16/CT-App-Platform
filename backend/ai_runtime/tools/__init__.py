"""
Provider-neutral tools for AI runtime agents.

Tools are registered in the global registry on import.
Import this package to register all built-in tools::

    import ai_runtime.tools  # noqa: F401 — side effect: tool registration
"""

from ai_runtime.tools import (  # noqa: F401
    analysis_artifacts,
    filesystem,
    policy_tools,
    sca_tools,
    subagent,
    vfs,
)
