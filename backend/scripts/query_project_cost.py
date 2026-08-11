"""Sum project analysis LLM cost from LangSmith root trace outputs."""
from __future__ import annotations

import os
import sys
from datetime import datetime


def _cost_from_outputs(outs: dict) -> tuple[float, int, int]:
    if not isinstance(outs, dict):
        return 0.0, 0, 0
    cost = float(outs.get("estimated_cost_usd") or 0)
    inp = int(outs.get("input_tokens") or 0)
    out = int(outs.get("output_tokens") or 0)
    if cost or inp or out:
        return cost, inp, out
    last = outs.get("_last_response")
    if isinstance(last, dict):
        return (
            float(last.get("estimated_cost_usd") or 0),
            int(last.get("input_tokens") or 0),
            int(last.get("output_tokens") or 0),
        )
    return 0.0, 0, 0


def main() -> int:
    start_s = sys.argv[1] if len(sys.argv) > 1 else "2026-05-27T11:42:00+00:00"
    end_s = sys.argv[2] if len(sys.argv) > 2 else "2026-05-27T12:13:00+00:00"

    api_key = os.environ.get("LANGSMITH_API_KEY", "")
    if not api_key:
        print("ERROR: LANGSMITH_API_KEY not set", flush=True)
        return 1

    from langsmith import Client

    client = Client(api_key=api_key)
    langsmith_project = os.environ.get("LANGSMITH_PROJECT", "cognitivtrust-ai-runtime")
    start = datetime.fromisoformat(start_s.replace("Z", "+00:00"))
    end = datetime.fromisoformat(end_s.replace("Z", "+00:00"))

    roots = list(
        client.list_runs(
            project_name=langsmith_project,
            start_time=start,
            end_time=end,
            is_root=True,
            limit=100,
        )
    )
    pa_roots = [
        r
        for r in roots
        if "project_analysis" in (getattr(r, "name", "") or "")
        or "feature:project_analysis" in (getattr(r, "tags", None) or [])
    ]

    total_cost = total_in = total_out = 0.0
    print(f"Found {len(pa_roots)} project_analysis root traces\n", flush=True)

    for root in sorted(pa_roots, key=lambda r: r.start_time or datetime.min):
        full = client.read_run(str(root.id))
        outs = full.outputs if isinstance(full.outputs, dict) else {}
        cost, inp, out = _cost_from_outputs(outs)
        total_cost += cost
        total_in += inp
        total_out += out
        started = getattr(root, "start_time", None)
        print(
            f"{root.name}\n"
            f"  started={started}\n"
            f"  cost=${cost:.4f}  tokens in={inp:,} out={out:,}\n",
            flush=True,
        )

    print("---", flush=True)
    print(f"TOTAL_COST_USD={total_cost:.4f}", flush=True)
    print(f"total_input_tokens={int(total_in):,}", flush=True)
    print(f"total_output_tokens={int(total_out):,}", flush=True)
    print(f"total_tokens={int(total_in + total_out):,}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
