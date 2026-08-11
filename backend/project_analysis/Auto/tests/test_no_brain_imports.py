from __future__ import annotations

from pathlib import Path


def test_auto_package_does_not_import_brain_bridge() -> None:
    auto_root = Path(__file__).resolve().parents[1]
    forbidden = (
        "services.brain_bridge",
        "backend.services.brain_bridge",
        "brain_bridge",
    )
    offenders: list[str] = []

    for path in auto_root.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped.startswith(("import ", "from ")):
                continue
            if any(token in stripped for token in forbidden):
                offenders.append(f"{path.relative_to(auto_root)}: {stripped}")

    assert offenders == []
