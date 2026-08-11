"""Sum agent.* span costs under threat_modeler trace."""
import os
from langsmith import Client

client = Client(api_key=os.environ["LANGSMITH_API_KEY"])
proj = os.environ.get("LANGSMITH_PROJECT", "cognitivtrust-ai-runtime")
root_id = "fc5d1d43-9315-471d-a24f-97be97103d29"

agent_runs = []
off = 0
while off < 300:
    batch = list(
        client.list_runs(project_name=proj, trace_id=root_id, limit=100, offset=off)
    )
    agent_runs.extend([r for r in batch if (r.name or "").startswith("agent.")])
    if len(batch) < 100:
        break
    off += 100

print(f"agent.* runs: {len(agent_runs)}", flush=True)
print("names:", sorted({r.name for r in agent_runs}), flush=True)

total = 0.0
by_name: dict[str, float] = {}
for r in agent_runs:
    full = client.read_run(str(r.id))
    cost = float((full.outputs or {}).get("estimated_cost_usd") or 0)
    if cost:
        by_name[r.name] = by_name.get(r.name, 0) + cost
        total += cost

for name, cost in sorted(by_name.items(), key=lambda x: -x[1]):
    print(f"  {name}: ${cost:.4f}", flush=True)
print(f"SUM_AGENT_SPANS=${total:.4f}", flush=True)
