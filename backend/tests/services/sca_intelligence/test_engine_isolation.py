import ast
from pathlib import Path


def test_engine_isolation():
    """
    SPEC §16 row 13.2
    Parse backend/services/sca/engine.py AST; only allowed sca_intelligence import is
    from ai_engine.sca_intelligence.envelope import LLMAugmentation. Fails on any other.
    """
    engine_path = Path(__file__).parent.parent.parent.parent / "services" / "sca" / "engine.py"
    with open(engine_path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=str(engine_path))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert "sca_intelligence" not in alias.name, f"Forbidden import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if node.module and "sca_intelligence" in node.module:
                assert node.module == "ai_engine.sca_intelligence.envelope", f"Forbidden import module: {node.module}"
                for alias in node.names:
                    assert alias.name == "LLMAugmentation", f"Forbidden import name: {alias.name}"
