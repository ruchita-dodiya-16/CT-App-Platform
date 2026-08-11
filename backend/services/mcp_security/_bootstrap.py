"""Add the sibling ``ai_engine`` directory to ``sys.path``.

The mcp_security package depends on ``policy_intelligence`` modules that live
under ``backend/ai_engine``. Those imports are currently rooted at the
``ai_engine`` directory rather than the ``backend`` package, so this bootstrap
inserts that directory at process start. Importing this module is a no-op once
the path has already been registered.
"""

from __future__ import annotations

import os
import sys

_AI_ENGINE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "ai_engine",
)

if _AI_ENGINE_DIR not in sys.path:
    sys.path.insert(0, _AI_ENGINE_DIR)
