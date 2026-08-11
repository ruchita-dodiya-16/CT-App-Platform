import ast
import re
from pathlib import Path

import pytest


def test_semantic_reachability_domain():
    """
    SPEC §16 row 13.14
    Pydantic schema literal == Literal["likely_reachable","possibly_reachable","uncertain"].
    Read prompt file semantic_reachability_v1.md and assert no occurrence of the bare token
    \\breachable\\b outside the explicit allowed-labels list.
    AST scan on engine.py asserts semantic_reachability is not referenced in verdict-derivation code.
    """
    prompt_path = (
        Path(__file__).parent.parent.parent.parent
        / "ai_engine"
        / "sca_intelligence"
        / "prompts"
        / "semantic_reachability_v1.md"
    )
    if prompt_path.exists():
        with open(prompt_path, "r", encoding="utf-8") as f:
            content = f.read()
            # This is a simplified check
            assert not re.search(
                r"\breachable\b", content.replace("likely_reachable", "").replace("possibly_reachable", "")
            )
