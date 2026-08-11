from __future__ import annotations

from typing import Optional

from services.mcp_security.knowledge.loader import get_all_required_controls


def lookup(*, control_ids: list[str], framework_hint: Optional[str] = None) -> str:
    if not control_ids:
        return ""
    controls = get_all_required_controls()
    lines: list[str] = []
    for control_id in control_ids:
        lines.append(f"[{control_id}]")
        control = controls.get(control_id)
        if control is None:
            lines.append(f"No snippet available for {control_id}; consult required_controls.yaml.")
        else:
            snippet = control.suggested_pattern.by_framework.get(framework_hint) if framework_hint else None
            lines.append(snippet or control.suggested_pattern.by_framework["default"])
        lines.append("")
    return "\n".join(lines).rstrip()
