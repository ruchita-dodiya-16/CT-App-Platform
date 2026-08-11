#!/usr/bin/env python3
"""
Capture golden project-analysis outputs for parity regression testing.

Usage:
    cd backend
    python scripts/capture_golden.py --project-id 37 --slug jash-CT_M5

The script loads the analysis artifacts from the project workspace and writes
them to tests/golden/project_analysis/<slug>/ with a structural fingerprint.
Run this BEFORE any LangGraph/VFS migration changes to establish a baseline.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

# Add backend to sys.path
BACKEND_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("MANIFEST_SEMANTIC_LLM", "off")


def _load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"  WARNING: could not load {path}: {exc}", file=sys.stderr)
        return None


def _count_mermaid_nodes(mmd: str) -> int:
    """Count distinct node IDs in a Mermaid flowchart."""
    return len(set(re.findall(r"\b([A-Za-z][A-Za-z0-9_]*)\[", mmd)))


def _count_mermaid_edges(mmd: str) -> int:
    """Count edge lines in a Mermaid flowchart."""
    return len(re.findall(r"-->", mmd))


def _fingerprint(arch_mmd: str, threat_model: dict, validated: dict) -> dict:
    findings = validated.get("findings") or validated.get("verified_findings") or []
    threat_findings = threat_model.get("findings") or []

    severities = {}
    categories = {}
    for f in findings:
        sev = str(f.get("severity") or f.get("severity_label") or "unknown").lower()
        severities[sev] = severities.get(sev, 0) + 1
        cat = str(f.get("category") or "unknown").lower()
        categories[cat] = categories.get(cat, 0) + 1

    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "architecture": {
            "node_count": _count_mermaid_nodes(arch_mmd),
            "edge_count": _count_mermaid_edges(arch_mmd),
            "char_count": len(arch_mmd),
        },
        "threat_model": {
            "finding_count": len(threat_findings),
        },
        "validated": {
            "finding_count": len(findings),
            "severity_distribution": severities,
            "category_distribution": categories,
            "dominant_severity": max(severities, key=severities.get) if severities else "none",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture golden project-analysis outputs")
    parser.add_argument("--project-id", type=int, required=True, help="Project ID")
    parser.add_argument("--slug", required=True, help="Short slug for golden directory name")
    parser.add_argument("--org-id", type=int, default=None, help="Org ID (optional)")
    args = parser.parse_args()

    from dotenv import load_dotenv

    load_dotenv()

    from project_analysis.workspace import analysis_root

    src_dir = analysis_root(args.project_id, org_id=args.org_id)
    if not src_dir.is_dir():
        print(f"ERROR: analysis dir not found: {src_dir}", file=sys.stderr)
        sys.exit(1)

    arch_path = src_dir / "architecture.mmd"
    tm_path = src_dir / "threat_model.json"
    val_path = src_dir / "validated_deduplicated_threat_model.json"

    arch_mmd = arch_path.read_text(encoding="utf-8") if arch_path.is_file() else ""
    threat_model = _load_json(tm_path) or {}
    validated = _load_json(val_path) or {}

    out_dir = BACKEND_DIR / "tests" / "golden" / "project_analysis" / args.slug
    out_dir.mkdir(parents=True, exist_ok=True)

    if arch_mmd:
        (out_dir / "architecture.mmd").write_text(arch_mmd, encoding="utf-8")
        print(f"  Saved architecture.mmd ({len(arch_mmd)} chars)")

    if threat_model:
        (out_dir / "threat_model.json").write_text(json.dumps(threat_model, indent=2), encoding="utf-8")
        print(f"  Saved threat_model.json ({len(threat_model.get('findings', []))} findings)")

    if validated:
        (out_dir / "validated_deduplicated_threat_model.json").write_text(
            json.dumps(validated, indent=2), encoding="utf-8"
        )
        vf = validated.get("findings") or validated.get("verified_findings") or []
        print(f"  Saved validated_deduplicated_threat_model.json ({len(vf)} findings)")

    fp = _fingerprint(arch_mmd, threat_model, validated)
    (out_dir / "fingerprint.json").write_text(json.dumps(fp, indent=2), encoding="utf-8")
    print("  Saved fingerprint.json")
    print(json.dumps(fp, indent=2))
    print(f"\nGolden outputs saved to: {out_dir}")


if __name__ == "__main__":
    main()
