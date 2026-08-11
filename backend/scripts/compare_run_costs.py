"""Compare correct vs inflated LangSmith costs for two run windows."""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime
from pathlib import Path


def _load_env() -> None:
    env_path = Path(__file__).resolve().parents[2] / ".env"
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("LANGSMITH_") and "=" in line and not line.startswith("#"):
            k, _, v = line.partition("=")
            os.environ.setdefault(k, v)


def _wrong_sum_trace(client, proj: str, root_id: str) -> tuple[float, int]:
    runs = list(client.list_runs(project_name=proj, trace_id=root_id, limit=100))
    cms = [r for r in runs if r.name == "call_model"]
    total = 0.0
    for r in cms:
        time.sleep(0.15)
        try:
            full = client.read_run(str(r.id))
        except Exception:
            break
        o = full.outputs if isinstance(full.outputs, dict) else {}
        total += float(o.get("estimated_cost_usd") or 0)
    return total, len(cms)


def compare(label: str, start_s: str, end_s: str, client, proj: str) -> None:
    start = datetime.fromisoformat(start_s.replace("Z", "+00:00"))
    end = datetime.fromisoformat(end_s.replace("Z", "+00:00"))
    roots = list(
        client.list_runs(
            project_name=proj, start_time=start, end_time=end, is_root=True, limit=100
        )
    )
    pa = [r for r in roots if "project_analysis" in (r.name or "")]
    arch = [r for r in roots if r.name == "llm_router.chat"]

    correct = 0.0
    wrong = 0.0
    print(f"\n=== {label} ===")
    for r in pa + arch:
        time.sleep(0.4)
        full = client.read_run(str(r.id))
        o = full.outputs if isinstance(full.outputs, dict) else {}
        c = float(o.get("estimated_cost_usd") or 0)
        correct += c
        if r in pa:
            w, n = _wrong_sum_trace(client, proj, str(r.id))
            wrong += w
            print(f"  {r.name}")
            print(f"    correct=${c:.4f}  inflated_sum=${w:.2f}  call_model_spans={n}")
        else:
            print(f"  {r.name}")
            print(f"    correct=${c:.4f}")
    print(f"  TOTAL correct=${correct:.4f}  inflated_sum=${wrong:.2f}")


def main() -> int:
    _load_env()
    from langsmith import Client

    client = Client(api_key=os.environ["LANGSMITH_API_KEY"])
    proj = os.environ.get("LANGSMITH_PROJECT", "cognitivtrust-ai-runtime")
    compare("Project 47", "2026-05-29T11:11:00+00:00", "2026-05-29T11:21:00+00:00", client, proj)
    compare("Project 48", "2026-06-01T08:35:00+00:00", "2026-06-01T08:46:00+00:00", client, proj)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
