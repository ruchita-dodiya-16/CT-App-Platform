"""Report LangSmith LLM cost for a project analysis run (root traces only).

Usage:
  python scripts/cost_project_run.py <start_iso> <end_iso>

Example (project 48 last run):
  python scripts/cost_project_run.py 2026-06-01T08:35:00+00:00 2026-06-01T08:46:00+00:00

Uses each agent root trace's final estimated_cost_usd (not a sum of child spans,
which double-counts cumulative LangGraph state).
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime
from pathlib import Path


def _load_env() -> None:
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("LANGSMITH_") and "=" in line and not line.startswith("#"):
            k, _, v = line.partition("=")
            os.environ.setdefault(k, v)


def _cost_from_outputs(outs: dict) -> tuple[float, int, int]:
    cost = float(outs.get("estimated_cost_usd") or 0)
    inp = int(outs.get("input_tokens") or 0)
    out_t = int(outs.get("output_tokens") or 0)
    return cost, inp, out_t


def _read_root(client, run_id: str):
    for attempt in range(4):
        try:
            time.sleep(1.0 if attempt else 0.3)
            return client.read_run(str(run_id))
        except Exception as exc:
            if "429" in str(exc) and attempt < 3:
                time.sleep(8 * (attempt + 1))
                continue
            raise


def main() -> int:
    _load_env()
    if not os.environ.get("LANGSMITH_API_KEY"):
        print("ERROR: LANGSMITH_API_KEY not set", file=sys.stderr)
        return 1

    start_s = sys.argv[1] if len(sys.argv) > 1 else "2026-06-01T08:35:00+00:00"
    end_s = sys.argv[2] if len(sys.argv) > 2 else "2026-06-01T08:46:00+00:00"

    from langsmith import Client

    client = Client(api_key=os.environ["LANGSMITH_API_KEY"])
    proj = os.environ.get("LANGSMITH_PROJECT", "cognitivtrust-ai-runtime")
    start = datetime.fromisoformat(start_s.replace("Z", "+00:00"))
    end = datetime.fromisoformat(end_s.replace("Z", "+00:00"))

    roots = list(
        client.list_runs(
            project_name=proj,
            start_time=start,
            end_time=end,
            is_root=True,
            limit=100,
        )
    )
    pa_roots = [r for r in roots if "project_analysis" in (r.name or "")]
    arch_roots = [r for r in roots if r.name == "llm_router.chat"]

    total_cost = total_in = total_out = 0.0
    rows: list[tuple[str, float, int, int]] = []

    for root in sorted(pa_roots, key=lambda r: r.start_time or start):
        full = _read_root(client, str(root.id))
        outs = full.outputs if isinstance(full.outputs, dict) else {}
        cost, inp, out_t = _cost_from_outputs(outs)
        rows.append((root.name or "unknown", cost, inp, out_t))
        total_cost += cost
        total_in += inp
        total_out += out_t

    for root in arch_roots:
        full = _read_root(client, str(root.id))
        outs = full.outputs if isinstance(full.outputs, dict) else {}
        cost, inp, out_t = _cost_from_outputs(outs)
        rows.append(("architecture (llm_router.chat)", cost, inp, out_t))
        total_cost += cost
        total_in += inp
        total_out += out_t

    print(f"Window: {start_s} to {end_s}\n")
    for name, cost, inp, out_t in rows:
        print(f"  {name}")
        print(f"    ${cost:.4f}  in={inp:,}  out={out_t:,}\n")

    print("=== TOTAL ===")
    print(f"TOTAL_COST_USD={total_cost:.4f}")
    print(f"total_input_tokens={int(total_in):,}")
    print(f"total_output_tokens={int(total_out):,}")
    print(f"total_tokens={int(total_in + total_out):,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
