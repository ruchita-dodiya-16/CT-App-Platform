#!/usr/bin/env python3
"""
Phase 3 load test: verification agent with 100 concurrent invocations.

Compares p50/p95 latency against an SDK baseline. Both must be within +20%
before proceeding to Phase 4.

Usage:
    cd backend
    export AI_RUNTIME_ORCHESTRATOR=langgraph
    export LITELLM_PROXY_URL=http://localhost:4000
    python scripts/phase3_load_test.py --concurrency 100 --baseline-file phase3_baseline.json

Baseline file format:
    {"p50_ms": 8000, "p95_ms": 25000, "runtime": "claude_sdk"}

Gate (from migration plan):
    Both p50 and p95 latency must be within +20% of the baseline to proceed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(BACKEND_DIR))

VERIFICATION_SYSTEM_PROMPT = """\
You are a security verification agent. You will review a threat model finding
and confirm whether the evidence is valid.

Respond with a JSON object:
{
  "valid": true|false,
  "reason": "<one sentence>",
  "severity": "critical|high|medium|low|informational"
}
"""

VERIFICATION_USER_PROMPT = """\
Finding:
  title: Unvalidated user input in login endpoint
  file_path: src/auth/login.py
  line: 42
  evidence: "user_id = request.args.get('id')"
  severity: high

Verify this finding is real and well-evidenced. Return your JSON verdict.
"""


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    idx = int(len(sorted_vals) * pct / 100)
    idx = min(idx, len(sorted_vals) - 1)
    return sorted_vals[idx]


async def run_single_verification() -> tuple[float, bool]:
    """Run a single verification agent invocation. Returns (latency_ms, success)."""
    from ai_runtime.agent_runtime import run_agent
    from ai_runtime.schemas import AgentRequest, LLMCallMetadata

    req = AgentRequest(
        agent_key="verification-engine",
        system_prompt=VERIFICATION_SYSTEM_PROMPT,
        user_prompt=VERIFICATION_USER_PROMPT,
        model_alias="verifier",
        tools=[],
        metadata=LLMCallMetadata(
            feature_name="load_test",
            agent_key="verification-engine",
            pipeline_stage="verification",
            purpose="phase3_load_test",
        ),
        max_iterations=5,
        timeout_seconds=60.0,
    )

    t0 = time.monotonic()
    try:
        response = await run_agent(req)
        latency_ms = (time.monotonic() - t0) * 1000
        success = bool(response.result_text.strip())
        return latency_ms, success
    except Exception as exc:
        latency_ms = (time.monotonic() - t0) * 1000
        print(f"  [ERROR] {exc}", file=sys.stderr)
        return latency_ms, False


async def run_load_test(concurrency: int) -> dict[str, Any]:
    """Run concurrency invocations and collect latency stats."""
    print(f"Starting {concurrency} concurrent verification agent invocations...")
    t0 = time.monotonic()

    tasks = [run_single_verification() for _ in range(concurrency)]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    total_ms = (time.monotonic() - t0) * 1000
    latencies: list[float] = []
    errors = 0

    for r in results:
        if isinstance(r, Exception):
            errors += 1
        elif isinstance(r, tuple):
            latency_ms, success = r
            latencies.append(latency_ms)
            if not success:
                errors += 1

    stats: dict[str, Any] = {
        "runtime": os.environ.get("AI_RUNTIME_ORCHESTRATOR", "langgraph"),
        "concurrency": concurrency,
        "total_wall_ms": int(total_ms),
        "success_count": concurrency - errors,
        "error_count": errors,
        "p50_ms": int(percentile(latencies, 50)),
        "p95_ms": int(percentile(latencies, 95)),
        "p99_ms": int(percentile(latencies, 99)),
        "min_ms": int(min(latencies)) if latencies else 0,
        "max_ms": int(max(latencies)) if latencies else 0,
    }
    return stats


def check_gate(stats: dict[str, Any], baseline: dict[str, Any]) -> bool:
    """Apply the Phase 3 gate: p50 and p95 must be within +20% of baseline."""
    tolerance = 1.20  # +20%
    p50_ok = stats["p50_ms"] <= baseline["p50_ms"] * tolerance
    p95_ok = stats["p95_ms"] <= baseline["p95_ms"] * tolerance

    print("\nPhase 3 Gate Check:")
    print(
        f"  p50: {stats['p50_ms']}ms vs baseline {baseline['p50_ms']}ms "
        f"(limit: {int(baseline['p50_ms'] * tolerance)}ms) — {'PASS' if p50_ok else 'FAIL'}"
    )
    print(
        f"  p95: {stats['p95_ms']}ms vs baseline {baseline['p95_ms']}ms "
        f"(limit: {int(baseline['p95_ms'] * tolerance)}ms) — {'PASS' if p95_ok else 'FAIL'}"
    )

    return p50_ok and p95_ok


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 3 load test: verification agent")
    parser.add_argument("--concurrency", type=int, default=100, help="Number of concurrent agent invocations")
    parser.add_argument("--baseline-file", default="", help="Path to JSON baseline file from SDK run")
    parser.add_argument("--output-file", default="phase3_results.json", help="Where to save results JSON")
    args = parser.parse_args()

    from dotenv import load_dotenv

    load_dotenv()

    stats = asyncio.run(run_load_test(args.concurrency))

    print("\nLoad test results:")
    print(json.dumps(stats, indent=2))

    # Save results
    out_path = Path(args.output_file)
    out_path.write_text(json.dumps(stats, indent=2))
    print(f"\nResults saved to: {out_path}")

    # Gate check if baseline provided
    if args.baseline_file:
        baseline_path = Path(args.baseline_file)
        if not baseline_path.is_file():
            print(f"WARNING: Baseline file not found: {baseline_path}")
            sys.exit(0)
        baseline = json.loads(baseline_path.read_text())
        passed = check_gate(stats, baseline)
        sys.exit(0 if passed else 1)
    else:
        print("\nNo baseline file provided — save this output as the SDK baseline:")
        print(
            f"  python scripts/phase3_load_test.py --concurrency {args.concurrency} "
            f"--output-file phase3_sdk_baseline.json"
        )
        print("Then re-run with --baseline-file phase3_sdk_baseline.json")


if __name__ == "__main__":
    main()
