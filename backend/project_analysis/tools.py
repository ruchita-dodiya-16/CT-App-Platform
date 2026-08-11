"""
Custom tools for Project Analysis agents.

Agents use these to write outputs into the project-level analysis folder
(project_workspace/<project_id>/analysis/). Only three files are allowed:
architecture.mmd, threat_model.json, validated_deduplicated_threat_model.json.
Use save_analysis_artifact for those; use read_analysis_artifact to read them.
"""

from __future__ import annotations

import logging as _logging
import os
import re
from pathlib import Path
from typing import Any

from project_analysis.constants import (
    ANALYSIS_ARTIFACT_FILENAMES,
    ARCHITECTURE_STAGE_ARTIFACT_FILENAMES,
    META_ORCHESTRATOR_ARTIFACT_FILENAMES,
    PROJECT_ANALYSIS_PIPELINE_STAGE_ENV,
    THREAT_MODELER_STAGE_ARTIFACT_FILENAMES,
    VERIFICATION_STAGE_ARTIFACT_FILENAMES,
)
from project_analysis.workspace import analysis_root, project_root

_logger = _logging.getLogger(__name__)

PROJECT_ID_ERROR = "ERROR: project_id must be an integer."


def _safe_filename(name: str) -> str:
    return re.sub(r"[^\w.-]", "_", name).strip() or "output"


def _org_id_from_env() -> int | None:
    raw = os.getenv("PROJECT_ANALYSIS_ORG_ID", "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _get_analysis_dir(project_id: int) -> Path:
    pid = int(project_id)
    root = analysis_root(pid, org_id=_org_id_from_env())
    root.mkdir(parents=True, exist_ok=True)
    return root


def _get_project_workspace_dir(project_id: int) -> Path:
    pid = int(project_id)
    root = project_root(pid, org_id=_org_id_from_env()).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _resolve_workspace_path(project_id: int, requested_path: str | None) -> tuple[Path, Path] | None:
    workspace_root = _get_project_workspace_dir(project_id)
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


def _format_bytes(size: int) -> str:
    value = float(size)
    units = ["B", "KB", "MB", "GB", "TB"]
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{size} B"


def _relative_workspace_path(path: Path, workspace_root: Path) -> str:
    return path.relative_to(workspace_root).as_posix() or "."


def _path_kind(path: Path) -> str:
    if path.is_dir():
        return "directory"
    if path.is_file():
        return "file"
    return "other"


def _workspace_listing_header(
    workspace_root: Path,
    requested_path: str,
    target_path: Path,
) -> list[str]:
    return [
        "WORKSPACE LISTING",
        f"workspace_root: {workspace_root.as_posix()}",
        f"requested_path: {requested_path}",
        f"resolved_path: {_relative_workspace_path(target_path, workspace_root)}",
        f"target_kind: {_path_kind(target_path)}",
        "",
    ]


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
    kind = _path_kind(path)
    try:
        stat = path.stat()
        _format_bytes(stat.st_size)
    except OSError as exc:
        return f"- name: {path.name}\n  kind: {kind}\n  path: {relative_path}\n  access: error\n  error: {exc}"

    details = [
        f"- name: {path.name}",
        f"  kind: {kind}",
        f"  path: {relative_path}",
        # f"  size: {size_text}",
    ]
    if path.is_dir():
        try:
            child_count = sum(1 for _ in path.iterdir())
            details.append(f"  entries: {child_count}")
        except OSError as exc:
            details.append("  entries: unknown")
            details.append(f"  error: {exc}")
    return "\n".join(details)


def _list_workspace_path(project_id: int, requested_path: str | None) -> str:
    resolved_pair = _resolve_workspace_path(project_id, requested_path)
    raw_path = (requested_path or ".").strip() or "."
    if resolved_pair is None:
        return (
            "ACCESS BLOCKED\n"
            f"requested_path: {raw_path}\n"
            "reason: not accessible because the path resolves outside project_workspace/<project_id>."
        )

    workspace_root, target_path = resolved_pair
    if not target_path.exists():
        return (
            "NOT ACCESSIBLE\n"
            f"requested_path: {raw_path}\n"
            f"resolved_path: {_relative_workspace_path(target_path, workspace_root)}\n"
            "reason: path does not exist inside project_workspace/<project_id>."
        )

    header = _workspace_listing_header(workspace_root, raw_path, target_path)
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


async def save_analysis_artifact(args: dict[str, Any]) -> dict[str, Any]:
    """
    Save content to the project analysis folder.
    Inputs:
    - project_id: Project id (integer)
    - filename: File name (e.g. threat_model.json, architecture_diagram.mmd)
    - content: Full file content to write
    """
    try:
        project_id = int(args.get("project_id", 0))
    except (TypeError, ValueError):
        return {"content": [{"type": "text", "text": PROJECT_ID_ERROR}]}
    filename = (args.get("filename") or "").strip()
    content = args.get("content", "")
    if not filename:
        return {"content": [{"type": "text", "text": "ERROR: filename is required."}]}
    safe_name = _safe_filename(filename)
    if safe_name not in ANALYSIS_ARTIFACT_FILENAMES:
        return {
            "content": [
                {
                    "type": "text",
                    "text": f"ERROR: Only these files are allowed in analysis folder: {list(ANALYSIS_ARTIFACT_FILENAMES)}.",
                }
            ]
        }
    analysis_dir = _get_analysis_dir(project_id)
    file_path = analysis_dir / safe_name
    try:
        file_path.write_text(content, encoding="utf-8")
        return {"content": [{"type": "text", "text": f"Saved to analysis folder: {file_path}"}]}
    except Exception as e:
        return {"content": [{"type": "text", "text": f"ERROR: Failed to save file: {e}"}]}


async def read_analysis_artifact(args: dict[str, Any]) -> dict[str, Any]:
    """
    Read a file from the project analysis folder.
    Inputs:
    - project_id: Project id (integer)
    - filename: File name to read
    """
    try:
        project_id = int(args.get("project_id", 0))
    except (TypeError, ValueError):
        return {"content": [{"type": "text", "text": PROJECT_ID_ERROR}]}
    filename = (args.get("filename") or "").strip()
    if not filename:
        return {"content": [{"type": "text", "text": "ERROR: filename is required."}]}
    safe_name = _safe_filename(filename)
    analysis_dir = _get_analysis_dir(project_id)
    file_path = analysis_dir / safe_name
    if not file_path.is_file():
        return {"content": [{"type": "text", "text": f"File not found in analysis folder: {file_path}"}]}
    try:
        text = file_path.read_text(encoding="utf-8")
        return {"content": [{"type": "text", "text": text}]}
    except Exception as e:
        return {"content": [{"type": "text", "text": f"ERROR: Failed to read file: {e}"}]}


async def validate_mermaid_diagram(args: dict[str, Any]) -> dict[str, Any]:
    """
    Validate Mermaid diagram file in project_workspace/<project_id>/analysis/<filename>.
    Inputs:
    - project_id: Project id (integer)
    - filename: File name (e.g. architecture.mmd)
    """
    try:
        project_id = int(args.get("project_id", 0))
    except (TypeError, ValueError):
        return {"content": [{"type": "text", "text": PROJECT_ID_ERROR}]}
    filename = (args.get("filename") or "").strip()
    if not filename:
        return {"content": [{"type": "text", "text": "ERROR: filename is required (e.g. architecture.mmd)."}]}
    safe_name = _safe_filename(filename)
    analysis_dir = _get_analysis_dir(project_id)
    file_path = analysis_dir / safe_name
    if not file_path.is_file():
        return {
            "content": [{"type": "text", "text": f"File not found: {filename} in analysis folder {file_path.parent}"}]
        }
    try:
        content = file_path.read_text(encoding="utf-8")
    except Exception as e:
        return {"content": [{"type": "text", "text": f"ERROR: Failed to read file: {e}"}]}
    validation_result = _validate_mermaid_content(content)
    return {"content": [{"type": "text", "text": validation_result}]}


def _list_analysis_outputs(
    project_id: int,
    expected_filenames: set[str],
    *,
    scope_label: str | None = None,
) -> str:
    """List analysis dir contents and first 10 lines of each file. expected_filenames defines required set for missing/extra."""
    analysis_dir = _get_analysis_dir(project_id)
    if not analysis_dir.is_dir():
        return f"Analysis folder does not exist: {analysis_dir}"
    lines: list[str] = []
    if scope_label:
        lines.append(f"Artifact check scope: {scope_label}")
    for child in sorted(analysis_dir.iterdir()):
        if child.is_file():
            lines.append(child.name)
            try:
                content = child.read_text(encoding="utf-8", errors="replace")
                head = content.splitlines()[:10]
                if head:
                    lines.extend(head)
                else:
                    lines.append("(file is empty)")
            except Exception as e:
                lines.append(f"(read error: {e})")
            lines.append("")
    present = {f.name for f in analysis_dir.iterdir() if f.is_file()}
    extra = sorted(present - expected_filenames)
    missing = sorted(expected_filenames - present)
    if missing:
        lines.append(f"WARNING: Missing required files: {missing}")
    else:
        lines.append("OK: All required analysis files present.")
    if extra:
        lines.append(f"WARNING: Unexpected files present: {extra}")
    return "\n".join(lines)


def set_list_outputs_pipeline_stage(stage: str | None) -> None:
    """Scope list_analysis_outputs checks to the active pipeline stage (see constants)."""
    if stage:
        os.environ[PROJECT_ANALYSIS_PIPELINE_STAGE_ENV] = stage.strip()
    else:
        os.environ.pop(PROJECT_ANALYSIS_PIPELINE_STAGE_ENV, None)


def _expected_filenames_for_list(
    orchestrator_type: str,
    pipeline_stage: str | None = None,
) -> set[str]:
    """Resolve required artifact filenames for list/verify (stage-aware when scoped)."""
    stage = (pipeline_stage or os.getenv(PROJECT_ANALYSIS_PIPELINE_STAGE_ENV, "")).strip().lower()
    if stage == "architecture":
        return set(ARCHITECTURE_STAGE_ARTIFACT_FILENAMES)
    if stage == "threat_modeler":
        return set(THREAT_MODELER_STAGE_ARTIFACT_FILENAMES)
    if stage in ("verification", "verification_engine", "verification-engine"):
        return set(VERIFICATION_STAGE_ARTIFACT_FILENAMES)
    if orchestrator_type == "pr_orchestrator":
        return set(ANALYSIS_ARTIFACT_FILENAMES)
    return set(META_ORCHESTRATOR_ARTIFACT_FILENAMES)


def _expected_filenames_for_orchestrator(orchestrator_type: str) -> set[str]:
    """Backward-compatible alias for callers that do not pass a pipeline stage."""
    return _expected_filenames_for_list(orchestrator_type)


async def list_analysis_outputs(args: dict[str, Any]) -> dict[str, Any]:
    try:
        raw_id = args.get("project_id")
        if raw_id is None or raw_id == "" or raw_id == 0:
            return {
                "content": [
                    {
                        "type": "text",
                        "text": (f"ERROR: project_id is required and must be a non-zero integer. Received: {raw_id!r}"),
                    }
                ]
            }
        project_id = int(raw_id)
        if project_id <= 0:
            return {
                "content": [
                    {
                        "type": "text",
                        "text": f"ERROR: project_id must be a positive integer. Received: {raw_id!r}",
                    }
                ]
            }
    except (TypeError, ValueError) as exc:
        _logger.warning("list_analysis_outputs: invalid project_id %r: %s", args.get("project_id"), exc)
        return {
            "content": [
                {
                    "type": "text",
                    "text": (f"ERROR: project_id must be an integer. Received: {args.get('project_id')!r} — {exc}"),
                }
            ]
        }
    except Exception as exc:
        _logger.exception("list_analysis_outputs: unexpected error: %s", exc)
        return {"content": [{"type": "text", "text": f"ERROR: Unexpected error: {exc}"}]}
    orchestrator_type = (args.get("orchestrator_type") or "meta_orchestrator").strip()
    pipeline_stage = args.get("pipeline_stage")
    if pipeline_stage is not None:
        pipeline_stage = str(pipeline_stage).strip() or None
    expected = _expected_filenames_for_list(orchestrator_type, pipeline_stage)
    scope_label = pipeline_stage or os.getenv(PROJECT_ANALYSIS_PIPELINE_STAGE_ENV, "").strip() or None
    try:
        text = _list_analysis_outputs(project_id, expected, scope_label=scope_label)
    except Exception as exc:
        _logger.exception("list_analysis_outputs: error listing outputs for project_id=%s: %s", project_id, exc)
        text = f"ERROR: Could not list analysis outputs for project_id={project_id}: {exc}"
    return {"content": [{"type": "text", "text": text}]}


async def verify_analysis_artifacts(args: dict[str, Any]) -> dict[str, Any]:
    try:
        project_id = int(args.get("project_id", 0))
    except (TypeError, ValueError):
        return {"content": [{"type": "text", "text": PROJECT_ID_ERROR}]}
    orchestrator_type = (args.get("orchestrator_type") or "meta_orchestrator").strip()
    pipeline_stage = args.get("pipeline_stage")
    if pipeline_stage is not None:
        pipeline_stage = str(pipeline_stage).strip() or None
    expected = _expected_filenames_for_list(orchestrator_type, pipeline_stage)
    scope_label = pipeline_stage or os.getenv(PROJECT_ANALYSIS_PIPELINE_STAGE_ENV, "").strip() or None
    return {
        "content": [
            {
                "type": "text",
                "text": _list_analysis_outputs(project_id, expected, scope_label=scope_label),
            }
        ]
    }


async def list_project_workspace(args: dict[str, Any]) -> dict[str, Any]:
    try:
        project_id = int(args.get("project_id", 0))
    except (TypeError, ValueError):
        return {"content": [{"type": "text", "text": PROJECT_ID_ERROR}]}
    requested_path = args.get("path")
    return {
        "content": [
            {
                "type": "text",
                "text": _list_workspace_path(project_id, str(requested_path) if requested_path is not None else "."),
            }
        ]
    }


def _validate_mermaid_content(content: str) -> str:
    """Validate Mermaid diagram content; returns a single message string (PASSED or FAILED + errors)."""
    lines = content.strip().split("\n")
    errors: list[str] = []
    warnings: list[str] = []
    node_pattern = re.compile(r"^[A-Za-z][A-Za-z0-9_]*\[.*\]$")
    banned_tokens = ["[GET", "[POST", "[(", ")]", "]]", "==>", ":::", "<--"]
    subgraph_stack: list[int] = []
    in_subgraph = False

    if not lines or lines[0].strip() != "flowchart TD":
        errors.append("ERROR: First line must be exactly 'flowchart TD'")

    for i, line in enumerate(lines, 1):
        line_stripped = line.strip()
        if not line_stripped:
            continue
        for token in banned_tokens:
            if token in line_stripped:
                # Allow <--> (bidirectional arrow): skip the <-- match when the full
                # sequence is <--> so valid bidirectional edges are not rejected.
                if token == "<--" and "<-->" in line_stripped:
                    continue
                errors.append(f"ERROR: Banned token '{token}' found on line {i}: '{line_stripped}'")
        if line_stripped.startswith("subgraph"):
            if in_subgraph:
                errors.append(f"ERROR: Nested subgraphs not allowed on line {i}")
            else:
                if not re.match(r'subgraph\s+"[^"]*"', line_stripped):
                    errors.append(f"ERROR: Subgraph title must be quoted on line {i}: '{line_stripped}'")
                subgraph_stack.append(i)
                in_subgraph = True
        elif line_stripped == "end" and in_subgraph:
            subgraph_stack.pop()
            if not subgraph_stack:
                in_subgraph = False
        elif "-->" in line_stripped or "--->" in line_stripped or "-.->" in line_stripped or "<-->" in line_stripped:
            # Arrow/edge check comes BEFORE the node-bracket check so that edge lines
            # that contain inline node labels (e.g. A["x"] --> B["y"]) are not
            # misclassified as standalone node definitions.
            arrow_line = line_stripped
            # Normalise <--> to --> for chained-arrow counting (bidirectional is fine).
            check_line = arrow_line.replace("<-->", "-->")
            if check_line.count("-->") > 1:
                errors.append(f"ERROR: Chained arrows not allowed on line {i}: '{line_stripped}'")
            if "|" in line_stripped:
                parts = line_stripped.split("|")
                if len(parts) >= 2:
                    label_part = parts[1].strip()
                    if not label_part.startswith('"') or not label_part.endswith('"'):
                        errors.append(
                            f"ERROR: Edge label must be enclosed in double quotes on line {i}: '{line_stripped}'"
                        )
        elif "[" in line_stripped and "]" in line_stripped and not line_stripped.startswith("subgraph"):
            # Only reached for lines that have brackets but NO arrow — i.e. standalone
            # node definitions like NodeID["Label"].
            if not node_pattern.match(line_stripped):
                errors.append(
                    f"ERROR: Invalid node format on line {i}. Node ID must match ^[A-Za-z][A-Za-z0-9_]*$ and label quoted: '{line_stripped}'"
                )
            else:
                node_id = line_stripped.split("[")[0]
                label_part = line_stripped[len(node_id) :]
                if not (label_part.startswith('["') and label_part.endswith('"]')):
                    errors.append(f"ERROR: Node label must be enclosed in double quotes on line {i}: '{line_stripped}'")

    if subgraph_stack:
        errors.append(f"ERROR: Unclosed subgraph(s) at line(s): {', '.join(map(str, subgraph_stack))}")

    for i, line in enumerate(lines, 1):
        line_stripped = line.strip()
        if not line_stripped or line_stripped.startswith("subgraph") or line_stripped == "end":
            continue
        if "[" in line_stripped and "]" in line_stripped:
            if line_stripped.count("[") != line_stripped.count("]"):
                errors.append(f"ERROR: Unbalanced brackets on line {i}: '{line_stripped}'")

    if errors:
        out = "VALIDATION FAILED\n" + "\n".join(errors)
        if warnings:
            out += "\n\nWARNINGS:\n" + "\n".join(warnings)
        return out
    out = "VALIDATION PASSED: Mermaid diagram syntax is valid"
    if warnings:
        out += "\n\nWARNINGS:\n" + "\n".join(warnings)
    return out


def get_project_analysis_tools() -> list:
    """Return list of tool functions (for backward compatibility)."""
    return [
        save_analysis_artifact,
        read_analysis_artifact,
        validate_mermaid_diagram,
        list_analysis_outputs,
        verify_analysis_artifacts,
        list_project_workspace,
    ]
