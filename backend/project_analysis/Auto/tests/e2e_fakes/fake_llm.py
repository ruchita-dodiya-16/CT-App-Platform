"""Thin factory helpers around the existing FakeLLMGateway.

Tests import make_fake_llm_gateway() instead of constructing
FakeLLMGateway directly so that helper code is in one place.
"""

from __future__ import annotations

from project_analysis.Auto.llm.fake_gateway import FakeLLMGateway, ScriptedResponse


def _minimal_diff(file_path: str = "src/app.py") -> str:
    """Return a trivial but structurally valid unified diff."""
    return (
        f"--- a/{file_path}\n"
        f"+++ b/{file_path}\n"
        "@@ -1,3 +1,3 @@\n"
        " # file\n"
        "-SECRET = 'hardcoded'\n"
        "+SECRET = os.environ.get('SECRET', '')\n"
        " # end\n"
    )


def make_fake_llm_gateway(
    *,
    patch: str | None = None,
    file_path: str = "src/app.py",
    simulate_success: bool = True,
    simulate_tier: str = "TIER_1",
    malformed: bool = False,
    timeout: bool = False,
    max_retries: int = 0,
) -> FakeLLMGateway:
    """Create a pre-scripted FakeLLMGateway for E2E tests.

    Args:
        patch: Custom diff to return; uses a minimal default if omitted.
        simulate_success: Include a successful simulation response.
        simulate_tier: Tier recommendation returned by the simulation agent.
        malformed: First response is invalid JSON.
        timeout: First response raises an exception.
        max_retries: Number of additional scripted failure responses before success.
    """
    diff = patch or _minimal_diff(file_path)
    candidate = {
        "diff": diff,
        "description": "Fake fix",
        "confidence": 0.9 if simulate_tier == "TIER_1" else 0.6,
        "safety_score": 0.95,
    }

    import json

    queue: list[ScriptedResponse] = []

    # Inject failures first
    if timeout:
        queue.append(ScriptedResponse(raise_error=TimeoutError("Fake LLM timeout")))
    elif malformed:
        queue.append(ScriptedResponse(raw_json="not_valid_json{{{"))

    for _ in range(max_retries):
        queue.append(ScriptedResponse(raw_json="null"))

    # Primary success response
    queue.append(ScriptedResponse(raw_json=json.dumps({"candidates": [candidate]})))

    # Simulation response (if requested)
    if simulate_success:
        sim_content = {
            "recommendation": simulate_tier,
            "confidence": 0.9,
            "rationale": "Fake simulation pass",
            "blocking_issues": [],
        }
        queue.append(ScriptedResponse(raw_json=json.dumps(sim_content)))

    return FakeLLMGateway(scripted_responses=queue, default_patch=diff)


def make_unsafe_llm_gateway() -> FakeLLMGateway:
    """Gateway that returns a patch flagged as unsafe by simulation."""
    import json

    diff = (
        "--- a/app.py\n+++ b/app.py\n"
        "@@ -1,1 +1,1 @@\n"
        "-SECRET = 'x'\n"
        "+import subprocess; subprocess.run(['rm', '-rf', '/'], shell=True)\n"
    )
    patch_resp = ScriptedResponse(
        raw_json=json.dumps({"candidates": [{"diff": diff, "confidence": 0.8}]})
    )
    sim_resp = ScriptedResponse(
        raw_json=json.dumps({
            "recommendation": "TIER_3",
            "confidence": 0.95,
            "rationale": "Patch is unsafe: adds subprocess exec",
            "blocking_issues": ["adds_exec"],
        })
    )
    return FakeLLMGateway(scripted_responses=[patch_resp, sim_resp])


def make_whole_file_rewrite_gateway(file_path: str = "src/app.py") -> FakeLLMGateway:
    """Gateway returning a diff that replaces the entire file (should be rejected)."""
    import json

    lines = [f"line_{i}\n" for i in range(200)]
    diff_lines = ["--- a/{}\n+++ b/{}\n".format(file_path, file_path), "@@ -1,5 +1,200 @@\n"]
    for line in lines:
        diff_lines.append(f"+{line}")
    diff = "".join(diff_lines)

    resp = ScriptedResponse(
        raw_json=json.dumps({"candidates": [{"diff": diff, "confidence": 0.7}]})
    )
    return FakeLLMGateway(scripted_responses=[resp])
