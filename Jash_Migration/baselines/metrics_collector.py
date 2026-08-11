#!/usr/bin/env python3
"""
metrics_collector.py — Collect per-run metrics for parity measurement.

Taps structured backend logs or LangSmith API to extract:
  - Per-stage token counts (input + output)
  - Per-stage latency (ms)
  - Per-stage cost (USD)
  - Total LLM call count
  - List of models used

Usage:
    # From structured backend logs (preferred — no external API needed):
    python metrics_collector.py --log-file /path/to/worker.log --project-id 42

    # From LangSmith (requires LANGSMITH_API_KEY):
    python metrics_collector.py --langsmith --project-id 42 --run-name "cognitivtrust-parity"

    # Write directly to a run directory:
    python metrics_collector.py --log-file worker.log --project-id 42 \
        --write-to Jash_Migration/baselines/my-repo/migrated/

Output is a JSON block compatible with run_metadata.json for use by diff_runs.py.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Log-based collector
# ---------------------------------------------------------------------------

_STAGE_PATTERNS = [
    ("runtime_config", re.compile(r"Stage 1.*project_id=(\d+).*tokens=(\d+).*latency_ms=(\d+)")),
    ("architecture",   re.compile(r"Stage 2.*project_id=(\d+).*tokens=(\d+).*latency_ms=(\d+)")),
    ("threat_modeler", re.compile(r"Stage 3.*project_id=(\d+).*tokens=(\d+).*latency_ms=(\d+)")),
    ("verification",   re.compile(r"Stage 4.*project_id=(\d+).*tokens=(\d+).*latency_ms=(\d+)")),
]

_COST_PATTERN = re.compile(r"estimated_cost_usd=([\d.]+)")
_MODEL_PATTERN = re.compile(r"resolved_model=([\w/.-]+)")


def collect_from_log(log_path: str, project_id: int) -> dict[str, Any]:
    """Parse worker log file for metrics from a single project_id run."""
    pid_str = str(project_id)
    stages: dict[str, dict[str, Any]] = {}
    total_cost = 0.0
    models_used: set[str] = set()
    llm_call_count = 0

    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if pid_str not in line:
                    continue

                # LLM call cost / model
                cost_m = _COST_PATTERN.search(line)
                if cost_m:
                    llm_call_count += 1
                    try:
                        total_cost += float(cost_m.group(1))
                    except ValueError:
                        pass

                model_m = _MODEL_PATTERN.search(line)
                if model_m:
                    models_used.add(model_m.group(1))

                # Stage summary lines
                for stage_name, pattern in _STAGE_PATTERNS:
                    m = pattern.search(line)
                    if m and m.group(1) == pid_str:
                        stages[stage_name] = {
                            "total_tokens": int(m.group(2)),
                            "latency_ms": int(m.group(3)),
                        }
                        break

    except FileNotFoundError:
        print(f"ERROR: log file not found: {log_path}", file=sys.stderr)
        return {}

    total_tokens = sum(s.get("total_tokens", 0) for s in stages.values())
    total_latency = sum(s.get("latency_ms", 0) for s in stages.values())

    return {
        "project_id": project_id,
        "source": "log",
        "log_file": str(log_path),
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost, 6),
        "total_latency_ms": total_latency,
        "total_llm_calls": llm_call_count,
        "models_used": sorted(models_used),
        "stages": stages,
    }


# ---------------------------------------------------------------------------
# LangSmith collector
# ---------------------------------------------------------------------------

def collect_from_langsmith(project_id: int, langsmith_project: str = "cognitivtrust-parity",
                           run_tags: list[str] | None = None) -> dict[str, Any]:
    """Pull metrics from LangSmith API for a given project_id run.

    Requires: pip install langsmith
    Env: LANGSMITH_API_KEY, LANGSMITH_ENDPOINT (optional)
    """
    try:
        from langsmith import Client
    except ImportError:
        print("ERROR: langsmith not installed. Run: pip install langsmith", file=sys.stderr)
        return {}

    api_key = os.getenv("LANGSMITH_API_KEY")
    if not api_key:
        print("ERROR: LANGSMITH_API_KEY not set", file=sys.stderr)
        return {}

    client = Client(api_key=api_key)
    filter_tags = run_tags or [f"project_id:{project_id}"]

    try:
        runs = list(client.list_runs(
            project_name=langsmith_project,
            filter=f"tags contain '{filter_tags[0]}'",
            limit=100,
        ))
    except Exception as e:
        print(f"ERROR: LangSmith API error: {e}", file=sys.stderr)
        return {}

    if not runs:
        print(f"WARNING: No runs found in project '{langsmith_project}' with tags {filter_tags}")
        return {}

    total_tokens = 0
    total_cost = 0.0
    total_latency = 0
    llm_call_count = 0
    models_used: set[str] = set()
    stages: dict[str, dict[str, Any]] = {}

    for run in runs:
        usage = getattr(run, "prompt_tokens", 0) or 0
        usage += getattr(run, "completion_tokens", 0) or 0
        total_tokens += usage
        total_latency += getattr(run, "total_cost", 0) or 0

        cost = getattr(run, "total_cost", 0) or 0
        total_cost += float(cost)
        llm_call_count += 1

        model = getattr(run, "serialized", {}).get("kwargs", {}).get("model_name", "")
        if model:
            models_used.add(model)

        # Group by pipeline_stage tag
        tags = getattr(run, "tags", []) or []
        for tag in tags:
            if tag.startswith("stage:"):
                stage = tag.split(":", 1)[1]
                if stage not in stages:
                    stages[stage] = {"total_tokens": 0, "latency_ms": 0, "cost_usd": 0.0}
                stages[stage]["total_tokens"] += usage
                stages[stage]["cost_usd"] += float(cost)

    return {
        "project_id": project_id,
        "source": "langsmith",
        "langsmith_project": langsmith_project,
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost, 6),
        "total_latency_ms": total_latency,
        "total_llm_calls": llm_call_count,
        "models_used": sorted(models_used),
        "stages": stages,
        "run_count": len(runs),
    }


# ---------------------------------------------------------------------------
# Token-counter wrapper (fallback when logs/LangSmith unavailable)
# ---------------------------------------------------------------------------

def collect_from_run_result(result: dict[str, Any]) -> dict[str, Any]:
    """Extract metrics from a result dict returned by meta_orchestrator_agent."""
    usage = result.get("usage") or {}
    return {
        "source": "run_result",
        "total_tokens": usage.get("total_tokens"),
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "total_cost_usd": usage.get("estimated_cost_usd"),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Collect PA run metrics for parity comparison.")
    parser.add_argument("--project-id", type=int, required=True)
    parser.add_argument("--log-file", help="Path to worker log file (structured logs)")
    parser.add_argument("--langsmith", action="store_true", help="Pull from LangSmith API")
    parser.add_argument("--langsmith-project", default="cognitivtrust-parity")
    parser.add_argument("--write-to", help="Directory to merge metrics into run_metadata.json")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()

    metrics: dict[str, Any] = {}

    if args.log_file:
        metrics = collect_from_log(args.log_file, args.project_id)
    elif args.langsmith:
        metrics = collect_from_langsmith(args.project_id, args.langsmith_project)
    else:
        parser.print_help()
        print("\nERROR: specify --log-file or --langsmith", file=sys.stderr)
        return 2

    if not metrics:
        print("No metrics collected.", file=sys.stderr)
        return 1

    if args.write_to:
        out_dir = Path(args.write_to)
        meta_path = out_dir / "run_metadata.json"
        existing: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                with open(meta_path) as f:
                    existing = json.load(f)
            except Exception:
                pass
        existing.update(metrics)
        with open(meta_path, "w") as f:
            json.dump(existing, f, indent=2)
        print(f"Metrics written to: {meta_path}")

    if args.json or not args.write_to:
        print(json.dumps(metrics, indent=2))

    return 0


if __name__ == "__main__":
    sys.exit(main())
