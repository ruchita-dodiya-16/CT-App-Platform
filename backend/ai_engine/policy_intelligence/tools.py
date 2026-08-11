"""
Scoped Claude SDK tools for organisation policy distillation.

These tools only allow access within ``organization_workspace/<org_id>/`` and
only permit writes to ``rules/org_rules.yaml``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from policy_intelligence.rules_schema import rules_records_to_yaml_dict, validate_rules_document
from policy_intelligence.workspace_manager import ensure_org_workspace
from policy_intelligence.yaml_store import save_yaml

ORG_ID_ERROR = "ERROR: org_id must be a non-empty string or integer."


def _normalize_org_id(raw: Any) -> str | None:
    value = str(raw or "").strip()
    return value or None


def _org_root(org_id: str) -> Path:
    return ensure_org_workspace(org_id).resolve()


def _resolve_org_path(org_id: str, requested_path: str | None) -> tuple[Path, Path] | None:
    workspace_root = _org_root(org_id)
    raw_path = (requested_path or ".").strip() or "."
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = workspace_root / candidate
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(workspace_root)
    except ValueError:
        return None
    return workspace_root, resolved


def _relative_workspace_path(path: Path, workspace_root: Path) -> str:
    return path.relative_to(workspace_root).as_posix() or "."


def _path_kind(path: Path) -> str:
    if path.is_dir():
        return "directory"
    if path.is_file():
        return "file"
    return "other"


def _entry_group(path: Path) -> int:
    if path.is_dir():
        return 0
    if path.is_file():
        return 1
    return 2


def _sorted_directory_entries(target_path: Path) -> list[Path]:
    return sorted(
        target_path.iterdir(),
        key=lambda child: (_entry_group(child), child.name.lower()),
    )


def _describe_workspace_entry(path: Path, workspace_root: Path) -> str:
    relative_path = _relative_workspace_path(path, workspace_root)
    details = [
        f"- name: {path.name}",
        f"  kind: {_path_kind(path)}",
        f"  path: {relative_path}",
    ]
    if path.is_dir():
        try:
            details.append(f"  entries: {sum(1 for _ in path.iterdir())}")
        except OSError as exc:
            details.append("  entries: unknown")
            details.append(f"  error: {exc}")
    return "\n".join(details)


def _list_org_workspace_path(org_id: str, requested_path: str | None) -> str:
    resolved_pair = _resolve_org_path(org_id, requested_path)
    raw_path = (requested_path or ".").strip() or "."
    if resolved_pair is None:
        return (
            "ACCESS BLOCKED\n"
            f"requested_path: {raw_path}\n"
            "reason: path resolves outside organization_workspace/<org_id>."
        )

    workspace_root, target_path = resolved_pair
    if not target_path.exists():
        return (
            "NOT ACCESSIBLE\n"
            f"requested_path: {raw_path}\n"
            f"resolved_path: {_relative_workspace_path(target_path, workspace_root)}\n"
            "reason: path does not exist inside organization_workspace/<org_id>."
        )

    header = [
        "ORG WORKSPACE LISTING",
        f"workspace_root: {workspace_root.as_posix()}",
        f"requested_path: {raw_path}",
        f"resolved_path: {_relative_workspace_path(target_path, workspace_root)}",
        f"target_kind: {_path_kind(target_path)}",
        "",
    ]
    if target_path.is_file():
        return "\n".join(header + ["ENTRY", _describe_workspace_entry(target_path, workspace_root)])

    try:
        entries = _sorted_directory_entries(target_path)
    except OSError as exc:
        return "\n".join(header + [f"NOT ACCESSIBLE\nreason: failed to list directory: {exc}"])

    lines = header + [f"entry_count: {len(entries)}", "", "ENTRIES"]
    if not entries:
        lines.append("(empty directory)")
        return "\n".join(lines)
    for entry in entries:
        lines.append(_describe_workspace_entry(entry, workspace_root))
    return "\n".join(lines)


def _read_org_workspace_file(org_id: str, requested_path: str) -> str:
    resolved_pair = _resolve_org_path(org_id, requested_path)
    if resolved_pair is None:
        return (
            "ACCESS BLOCKED\n"
            f"requested_path: {requested_path}\n"
            "reason: path resolves outside organization_workspace/<org_id>."
        )
    workspace_root, file_path = resolved_pair
    if not file_path.is_file():
        return (
            "NOT ACCESSIBLE\n"
            f"requested_path: {requested_path}\n"
            f"resolved_path: {_relative_workspace_path(file_path, workspace_root)}\n"
            "reason: file does not exist."
        )
    try:
        return file_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"ERROR: failed to read file: {exc}"


def _write_org_rules_yaml(org_id: str, content: str) -> str:
    workspace_root = _org_root(org_id)
    target = workspace_root / "rules" / "org_rules.yaml"
    try:
        raw = yaml.safe_load(content)
    except yaml.YAMLError as exc:
        return f"ERROR: invalid YAML: {exc}"
    try:
        records = validate_rules_document(raw)
    except ValueError as exc:
        return f"ERROR: rules YAML validation failed: {exc}"
    normalized = rules_records_to_yaml_dict(records)
    save_yaml(target, normalized)
    return f"Saved rules YAML: {target.as_posix()} (rules={len(records)})"


def _validate_org_rules_yaml(org_id: str) -> str:
    workspace_root = _org_root(org_id)
    target = workspace_root / "rules" / "org_rules.yaml"
    if not target.is_file():
        return f"ERROR: rules file not found: {target.as_posix()}"
    try:
        raw = yaml.safe_load(target.read_text(encoding="utf-8"))
        records = validate_rules_document(raw)
    except (OSError, yaml.YAMLError, ValueError) as exc:
        return f"VALIDATION FAILED: {exc}"
    return f"VALIDATION PASSED: {target.as_posix()} (rules={len(records)})"


async def list_org_workspace(args: dict[str, Any]) -> dict[str, Any]:
    """List a file or directory inside organization_workspace/<org_id> only."""
    org_id = _normalize_org_id(args.get("org_id"))
    if org_id is None:
        return {"content": [{"type": "text", "text": ORG_ID_ERROR}]}
    requested_path = args.get("path")
    return {
        "content": [
            {
                "type": "text",
                "text": _list_org_workspace_path(
                    org_id,
                    str(requested_path) if requested_path is not None else ".",
                ),
            }
        ]
    }


async def read_org_workspace_file(args: dict[str, Any]) -> dict[str, Any]:
    """Read one text file inside organization_workspace/<org_id> only."""
    org_id = _normalize_org_id(args.get("org_id"))
    if org_id is None:
        return {"content": [{"type": "text", "text": ORG_ID_ERROR}]}
    requested_path = str(args.get("path") or "").strip()
    if not requested_path:
        return {"content": [{"type": "text", "text": "ERROR: path is required."}]}
    return {
        "content": [
            {
                "type": "text",
                "text": _read_org_workspace_file(org_id, requested_path),
            }
        ]
    }


async def write_org_rules_file(args: dict[str, Any]) -> dict[str, Any]:
    """Write organization_workspace/<org_id>/rules/org_rules.yaml."""
    org_id = _normalize_org_id(args.get("org_id"))
    if org_id is None:
        return {"content": [{"type": "text", "text": ORG_ID_ERROR}]}
    content = str(args.get("content") or "")
    if not content.strip():
        return {"content": [{"type": "text", "text": "ERROR: content is required."}]}
    return {
        "content": [
            {
                "type": "text",
                "text": _write_org_rules_yaml(org_id, content),
            }
        ]
    }


async def validate_org_rules_file(args: dict[str, Any]) -> dict[str, Any]:
    """Validate organization_workspace/<org_id>/rules/org_rules.yaml against the rules schema."""
    org_id = _normalize_org_id(args.get("org_id"))
    if org_id is None:
        return {"content": [{"type": "text", "text": ORG_ID_ERROR}]}
    return {
        "content": [
            {
                "type": "text",
                "text": _validate_org_rules_yaml(org_id),
            }
        ]
    }


def get_policy_intelligence_tools() -> list:
    """Return policy intelligence tool functions."""
    return [
        list_org_workspace,
        read_org_workspace_file,
        write_org_rules_file,
        validate_org_rules_file,
    ]
