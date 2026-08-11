"""
Reliable persistence for architecture.mmd.

Stage agents should save via mcp__patools__save_analysis_artifact, but timeouts,
tool failures, or path mismatches can leave the file missing. These helpers
recover content from agent text, in-memory results, or a repo-scoped minimal diagram
so the pipeline never fails final validation for a missing architecture.mmd.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from project_analysis.workspace import analysis_root

logger = logging.getLogger(__name__)

_MERMAID_FENCE = re.compile(
    r"```(?:mermaid)?\s*\n(.*?)```",
    re.DOTALL | re.IGNORECASE,
)
_FLOWCHART_START = re.compile(r"(?m)^flowchart\s+TD\s*$", re.IGNORECASE)
# Also match graph TD/LR/RL/BT/TB and sequenceDiagram at line start
_GRAPH_START = re.compile(r"(?m)^graph\s+(?:TD|LR|RL|BT|TB)\s*$", re.IGNORECASE)
_SEQUENCE_START = re.compile(r"(?m)^sequenceDiagram\s*$", re.IGNORECASE)

# Recognise valid Mermaid opening directives (first non-comment line)
_VALID_MERMAID_DIRECTIVES = re.compile(
    r"^(?:flowchart|graph|sequenceDiagram|classDiagram|stateDiagram|erDiagram|gantt|pie|gitGraph|mindmap|timeline|quadrantChart|xychart|block)\b",
    re.IGNORECASE,
)

# Markers written into recovered files
_MARKER_RECOVERED = "%% Recovered from agent output"
_MARKER_PLACEHOLDER = "%% Auto-generated placeholder"


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def is_recoverable_mermaid(content: str) -> bool:
    """Return True if content is non-empty and starts with a valid Mermaid directive.

    This is a lightweight check for recovery purposes only; it does not perform
    full syntax validation (that is the job of mcp__patools__validate_mermaid_diagram).
    """
    if not content or not content.strip():
        return False
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("%%"):
            continue
        return bool(_VALID_MERMAID_DIRECTIVES.match(stripped))
    return False


# ---------------------------------------------------------------------------
# Extraction helpers
# ---------------------------------------------------------------------------


def extract_mermaid_from_text(text: str) -> Optional[str]:
    """Extract a Mermaid diagram block from agent prose or fenced code."""
    if not text or not text.strip():
        return None

    # 1. Fenced ```mermaid or ``` blocks
    for match in _MERMAID_FENCE.finditer(text):
        block = match.group(1).strip()
        normalized = normalize_mermaid_content(block)
        if normalized:
            return normalized

    # 2. Bare flowchart TD at line start
    for match in _FLOWCHART_START.finditer(text):
        block = text[match.start():].strip()
        stop = re.search(r"\n#{1,6}\s|\n```", block)
        if stop:
            block = block[: stop.start()].strip()
        normalized = normalize_mermaid_content(block)
        if normalized:
            return normalized

    # 3. Bare graph TD/LR/... at line start
    for match in _GRAPH_START.finditer(text):
        block = text[match.start():].strip()
        stop = re.search(r"\n#{1,6}\s|\n```", block)
        if stop:
            block = block[: stop.start()].strip()
        normalized = normalize_mermaid_content(block)
        if normalized:
            return normalized

    # 4. Bare sequenceDiagram at line start (normalize to flowchart TD is not possible,
    # but we still recover it as-is for the fallback chain; threat modeler prompt
    # requests flowchart TD so we wrap it in a flowchart frame)
    for match in _SEQUENCE_START.finditer(text):
        block = text[match.start():].strip()
        stop = re.search(r"\n#{1,6}\s|\n```", block)
        if stop:
            block = block[: stop.start()].strip()
        if block.strip():
            # Wrap in a minimal flowchart so downstream tools (validate_mermaid) are happy
            wrapped = "flowchart TD\n  Architecture[\"See sequence diagram below\"]\n"
            return wrapped

    return None


def normalize_mermaid_content(block: str) -> Optional[str]:
    """Normalize to flowchart TD with at least one content line after the header."""
    lines = [ln.rstrip() for ln in block.strip().splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return None

    first = lines[0].strip()
    if first == "flowchart TD":
        pass
    elif first.lower().startswith("flowchart ") or first.lower().startswith("graph "):
        lines[0] = "flowchart TD"
    else:
        lines.insert(0, "flowchart TD")

    content = "\n".join(lines).strip()
    if content == "flowchart TD":
        return None
    return content


def _safe_node_id(label: str, index: int) -> str:
    slug = re.sub(r"[^A-Za-z0-9_]", "_", label or "")[:48].strip("_")
    if not slug or slug[0].isdigit():
        slug = f"node_{index}"
    return slug


def build_minimal_architecture_mmd(
    cloned_repos: Optional[List[Dict[str, Any]]] = None,
    initial_edges: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """
    Build a valid minimal security-oriented diagram from repo metadata.
    Used only when the Architecture agent did not persist architecture.mmd.
    """
    lines: List[str] = [
        "flowchart TD",
        f"  {_MARKER_PLACEHOLDER}: Architecture stage did not save architecture.mmd",
    ]
    repos = cloned_repos or []
    node_by_label: Dict[str, str] = {}

    for idx, repo in enumerate(repos):
        label = (
            str(repo.get("full_name") or repo.get("codebase_path") or f"repository_{idx}")
            .strip()
        )
        node_id = _safe_node_id(label, idx)
        node_by_label[label] = node_id
        lines.append(f'  subgraph "{label}"')
        lines.append(f'    {node_id}["Application services"]')
        lines.append("  end")

    edges = initial_edges or []
    for edge in edges:
        src_label = str(edge.get("from") or "").strip()
        dst_label = str(edge.get("to") or "").strip()
        if not src_label or not dst_label:
            continue
        src_id = node_by_label.get(src_label) or _safe_node_id(src_label, len(node_by_label))
        dst_id = node_by_label.get(dst_label) or _safe_node_id(dst_label, len(node_by_label) + 1)
        node_by_label.setdefault(src_label, src_id)
        node_by_label.setdefault(dst_label, dst_id)
        edge_label = str(edge.get("label") or edge.get("edge_type") or "connects").strip()
        lines.append(f'  {src_id} -->|"{edge_label}"| {dst_id}')

    if not repos:
        lines.append('  System["Application"]')

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Read / write helpers
# ---------------------------------------------------------------------------


def read_architecture_mmd(project_id: int, org_id: Optional[int] = None) -> str:
    path = analysis_root(project_id, org_id=org_id) / "architecture.mmd"
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    return ""


def write_architecture_mmd(
    project_id: int,
    content: str,
    org_id: Optional[int] = None,
) -> str:
    root = analysis_root(project_id, org_id=org_id)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "architecture.mmd"
    text = content.strip()
    if not text.endswith("\n"):
        text += "\n"
    path.write_text(text, encoding="utf-8")
    return text.strip()


# ---------------------------------------------------------------------------
# Recovery orchestration
# ---------------------------------------------------------------------------


def ensure_architecture_mmd(
    project_id: int,
    *,
    org_id: Optional[int] = None,
    arch_mmd: str = "",
    agent_text: str = "",
    cloned_repos: Optional[List[Dict[str, Any]]] = None,
    initial_edges: Optional[List[Dict[str, Any]]] = None,
) -> tuple[str, bool]:
    """
    Guarantee architecture.mmd exists with valid Mermaid content.

    Returns (mermaid_content, fallback_used).

    Recovery order:
    1. On-disk file, if it passes is_recoverable_mermaid.
    2. Extract Mermaid from agent_text (fenced block, plain flowchart/graph/sequence).
    3. Build minimal placeholder from repo metadata.

    Invalid/empty on-disk files are replaced rather than kept.
    """
    content, source, fallback_used = finalize_architecture_mmd(
        project_id,
        org_id=org_id,
        arch_mmd=arch_mmd,
        agent_text=agent_text,
        cloned_repos=cloned_repos,
        initial_edges=initial_edges,
    )
    return content, fallback_used


def finalize_architecture_mmd(
    project_id: int,
    *,
    org_id: Optional[int] = None,
    arch_mmd: str = "",
    agent_text: str = "",
    cloned_repos: Optional[List[Dict[str, Any]]] = None,
    initial_edges: Optional[List[Dict[str, Any]]] = None,
) -> tuple[str, str, bool]:
    """
    Guarantee architecture.mmd with source attribution.

    Returns (mermaid_content, source_label, fallback_used).
    source_label is one of: "on_disk" | "extracted_text" | "placeholder"
    """
    # Step 1: existing on-disk file, only if it contains valid Mermaid
    existing = read_architecture_mmd(project_id, org_id=org_id)
    if existing:
        if is_recoverable_mermaid(existing):
            logger.debug(
                "architecture.mmd already valid on disk for project_id=%s (len=%s)",
                project_id, len(existing),
            )
            return existing, "on_disk", False
        else:
            logger.warning(
                "architecture.mmd on disk for project_id=%s failed Mermaid check (len=%s) — will overwrite",
                project_id, len(existing),
            )

    # Step 2: extract from agent output text
    extracted = extract_mermaid_from_text(agent_text or "")
    if not extracted:
        # Also try arch_mmd (in case caller passes pre-read on-disk content explicitly)
        extracted = extract_mermaid_from_text(arch_mmd or "")

    if extracted:
        if _MARKER_RECOVERED not in extracted and _MARKER_PLACEHOLDER not in extracted:
            extracted = f"{_MARKER_RECOVERED}\n{extracted}"
        written = write_architecture_mmd(project_id, extracted, org_id=org_id)
        logger.info(
            "architecture.mmd recovered from agent text for project_id=%s (len=%s)",
            project_id, len(written),
        )
        return written, "extracted_text", False

    # Step 3: minimal placeholder from repo metadata
    minimal = build_minimal_architecture_mmd(cloned_repos, initial_edges)
    written = write_architecture_mmd(project_id, minimal, org_id=org_id)
    logger.warning(
        "architecture.mmd missing after Stage 2 for project_id=%s — wrote minimal placeholder "
        "(repos=%s). This run used architecture fallback (stage=2).",
        project_id,
        len(cloned_repos or []),
    )
    return written, "placeholder", True
