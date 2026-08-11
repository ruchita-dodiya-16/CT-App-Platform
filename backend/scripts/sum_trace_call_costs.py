"""Sum per-LLM-call cost (_last_response) for one LangSmith trace."""
import os
import sys
import time
from langsmith import Client

trace_root_name = sys.argv[1] if len(sys.argv) > 1 else "project_analysis.threat_modeler"
client = Client(api_key=os.environ["LANGSMITH_API_KEY"])
proj = os.environ.get("LANGSMITH_PROJECT", "cognitivtrust-ai-runtime")

roots = list(
    client.list_runs(
        project_name=proj,
        filter=f'and(eq(is_root, true), eq(name, "{trace_root_name}.agent_reasoner"))',
        limit=5,
    )
)
if not roots:
    roots = [r for r in client.list_runs(project_name=proj, is_root=True, limit=50) if trace_root_name in (r.name or "")]
root = roots[0]
print(f"root={root.name} id={root.id}", flush=True)

runs, off = [], 0
while True:
    batch = list(client.list_runs(project_name=proj, trace_id=root.id, limit=100, offset=off))
    runs.extend(batch)
    if len(batch) < 100:
        break
    off += 100

cms = [r for r in runs if r.name == "call_model"]
print(f"call_model count={len(cms)}", flush=True)

total = 0.0
for i, r in enumerate(cms):
    if i and i % 20 == 0:
        time.sleep(2)
        print(f"  ...{i}/{len(cms)} partial=${total:.4f}", flush=True)
    full = client.read_run(str(r.id))
    outs = full.outputs or {}
    last = outs.get("_last_response") or {}
    total += float(last.get("estimated_cost_usd") or 0)

print(f"TRACE_CALL_MODEL_TOTAL=${total:.4f}", flush=True)
root_full = client.read_run(str(root.id))
print(f"ROOT_OUTPUT_COST={(root_full.outputs or {}).get('estimated_cost_usd')}", flush=True)
