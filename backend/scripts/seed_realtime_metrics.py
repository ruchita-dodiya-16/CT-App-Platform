"""
Real-time Engineering Metrics seeding script.

Feeds data through EVERY live channel without touching the DB directly:

  Channel A — IDE Hook Events
    POST /api/v1/governance/policies/analyze  (same path as Cursor extension)
    Generates: agent_traces with event_type in
      {beforeSubmitPrompt, afterAgentResponse, afterFileEdit,
       beforeShellExecution, afterShellExecution, PostToolUse}

  Channel B — MCP Security Tool Calls
    POST /api/v1/mcp_security/intent
    POST /api/v1/mcp_security/plan_check
    POST /api/v1/mcp_security/diff_review
    Generates: agent_traces with event_type=mcp_tool_call

  Channel C — GitHub PR webhooks (real PRs via gh CLI)
    Creates actual branches + commits + PRs in test-yash-ct repos.
    GitHub App fires webhook → ngrok → platform → pr_analysis_runs created.

  Channel D — Metrics snapshot trigger
    POST /api/v1/metrics/snapshot  (triggers Celery task to compute snapshots)
"""

import hashlib
import random
import subprocess
import time
import uuid
from datetime import datetime, timezone

import requests

# ── Config ────────────────────────────────────────────────────────────────────

BASE_URL = "https://localhost"
TOKEN = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    ".eyJzdWIiOiIxIiwiZW1haWwiOiJtYXlhbmtyYW5naGFkaWE1NDE1NEBnbWFpbC5jb20iLCJvcmdfaWQiOjEsInJvbGVzIjpbImFkbWluIl0sImlhdCI6MTc3ODc5MTExNSwiZXhwIjoxNzc5Mzk1OTE1fQ"
    ".IiF7MMasnl90ZgLmzVlTo96HU-XxIjjHaAYSR510jv4"
)
ORG_ID = 1
GITHUB_ORG = "test-yash-ct"

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Content-Type": "application/json",
    "X-Org-ID": str(ORG_ID),
}

session = requests.Session()
session.headers.update(HEADERS)
session.verify = False  # self-signed cert on localhost

import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ── Real dev team data ────────────────────────────────────────────────────────

DEVELOPERS = [
    {"user_id": 1, "email": "mayank@cognitivtrust.com", "name": "mayankWIZ", "github": "mayankWIZ"},
    {"user_id": 1, "email": "ruchita@cognitivtrust.com", "name": "Ruchita Dodiya", "github": "Ruchita-Dodiya"},
    {"user_id": 1, "email": "viren@cognitivtrust.com", "name": "Viren", "github": "viren-cognitivTrust"},
    {"user_id": 1, "email": "yash@cognitivtrust.com", "name": "Yash Shah", "github": "yashshah-ct"},
]

REPOS = [
    {"name": "closing-orchestration-service", "lang": "Python", "feature": "loan-closing-v2"},
    {"name": "order-service", "lang": "Python", "feature": "order-state-machine"},
    {"name": "doc-ingestion-service", "lang": "Python", "feature": "doc-parser-refactor"},
    {"name": "submission-workflow-service", "lang": "TypeScript", "feature": "submission-validation"},
    {"name": "borrower-portal-service", "lang": "JavaScript", "feature": "portal-auth-redesign"},
    {"name": "compliance-docs-service", "lang": "Java", "feature": "compliance-report-api"},
]

MODELS = [
    ("claude-opus-4-5", 5.0, 15.0),  # (name, input $/M, output $/M)
    ("claude-sonnet-4-5", 3.0, 15.0),
    ("claude-haiku-3-5", 0.8, 4.0),
    ("gpt-4o", 2.5, 10.0),
    ("gpt-4o-mini", 0.15, 0.6),
]

PROMPT_INTENTS = [
    "feature_implementation",
    "bug_fix",
    "refactoring",
    "test_writing",
    "code_review",
    "documentation",
    "security_fix",
    "performance_optimization",
]

GENERATION_OUTCOMES = ["accepted", "accepted", "accepted", "modified", "modified", "abandoned"]


# ── Helpers ───────────────────────────────────────────────────────────────────


def api(path: str, payload: dict) -> dict:
    try:
        r = session.post(f"{BASE_URL}{path}", json=payload, timeout=15)
        return r.json()
    except Exception as e:
        return {"error": str(e)}


def rand_tokens(model_tuple):
    name, inp_rate, out_rate = model_tuple
    inp = random.randint(800, 12000)
    out = random.randint(400, 4000)
    cost = (inp * inp_rate + out * out_rate) / 1_000_000
    return name, inp, out, round(cost, 6)


def prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:64]


def conversation_id() -> str:
    return str(uuid.uuid4())


def generation_id() -> str:
    return str(uuid.uuid4())


def log(msg: str):
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


# ── Channel A: IDE Hook Events ────────────────────────────────────────────────


def send_hook_event(
    event_type: str,
    dev: dict,
    repo: dict,
    conv_id: str,
    gen_id: str,
    model_tuple=None,
    outcome: str = None,
    branch: str = None,
    prompt_text: str = "",
    file_path: str = "",
    code: str = "",
) -> dict:
    """
    Simulates one Cursor extension hook call through /v1/governance/policies/analyze.
    This is the exact same path the .vsix extension uses.
    """
    model_name, inp_tokens, out_tokens, cost = rand_tokens(model_tuple or random.choice(MODELS))
    branch_name = branch or f"feat/{repo['feature']}"
    payload = {
        "event_type": event_type,
        "hook_event_name": event_type,
        "ide_source": "cursor",
        "conversation_id": conv_id,
        "generation_id": gen_id,
        "repo_name": f"{GITHUB_ORG}/{repo['name']}",
        "branch_name": branch_name,
        "working_directory": f"/workspace/{repo['name']}",
        "user_email": dev["email"],
        "model_id": model_name,
        "input_tokens": inp_tokens if event_type in ("afterAgentResponse", "PostToolUse") else None,
        "output_tokens": out_tokens if event_type in ("afterAgentResponse", "PostToolUse") else None,
        "feature_tag": repo["feature"],
        "composer_mode": random.choice(["normal", "agent"]),
        "is_background_agent": False,
        "workspace_path": f"/Users/{dev['github']}/projects/{repo['name']}",
        "cursor_version": "0.50.3",
    }

    if prompt_text:
        payload["prompt"] = prompt_text
        payload["prompt_hash"] = prompt_hash(prompt_text)

    if file_path:
        payload["file_path"] = file_path

    if code:
        payload["code_snippet"] = code[:500]

    if outcome:
        # generation_outcome is set on the stop/completion event
        payload["stop_status"] = "complete"
        payload["session_reason"] = "completed"
        payload["generation_outcome"] = outcome

    if event_type in ("beforeShellExecution", "afterShellExecution"):
        payload["command"] = random.choice(
            [
                "pytest tests/ -x",
                "npm run build",
                "docker compose up -d",
                "git diff --stat HEAD",
                "ruff check .",
                "mypy backend/",
            ]
        )

    result = api("/api/v1/governance/policies/analyze", payload)
    return result


def run_full_dev_session(dev: dict, repo: dict, pr_branch: str = None):
    """
    Simulate a complete developer session:
    1. beforeSubmitPrompt (user types prompt)
    2. afterAgentResponse (AI responds with plan)
    3. PostToolUse × N (AI edits files)
    4. afterFileEdit × N (edits land)
    5. beforeShellExecution (run tests)
    6. afterShellExecution (tests pass)
    7. afterAgentResponse (final completion event with outcome)
    """
    conv_id = conversation_id()
    gen_id = generation_id()
    branch = pr_branch or f"feat/{repo['feature']}-{uuid.uuid4().hex[:6]}"
    model = random.choice(MODELS)
    outcome = random.choice(GENERATION_OUTCOMES)

    intent = random.choice(PROMPT_INTENTS)
    feature = repo["feature"]

    prompts = {
        "feature_implementation": f"Implement {feature} with proper error handling and unit tests",
        "bug_fix": f"Fix the null pointer exception in {feature} when input is empty",
        "refactoring": f"Refactor {feature} to use the repository pattern",
        "test_writing": f"Write comprehensive unit tests for {feature} covering edge cases",
        "code_review": f"Review and improve {feature} for security vulnerabilities",
        "security_fix": f"Fix SQL injection vulnerability in {feature} data layer",
        "performance_optimization": f"Optimize {feature} database queries — slow at 10k records",
        "documentation": f"Add OpenAPI documentation for {feature} endpoints",
    }
    prompt_text = prompts.get(intent, f"Implement {feature}")

    lang_files = {
        "Python": [f"src/{feature.replace('-', '_')}.py", "tests/test_service.py", "requirements.txt"],
        "TypeScript": [f"src/{feature.replace('-', '_')}.ts", "src/index.ts", "package.json"],
        "JavaScript": [f"src/{feature.replace('-', '_')}.js", "tests/test.js", "package.json"],
        "Java": [f"src/main/java/{feature.replace('-', '_')}.java", "pom.xml"],
        "HCL": ["main.tf", "variables.tf"],
    }
    files = lang_files.get(repo.get("lang", "Python"), [f"src/{feature}.py"])

    # 1. beforeSubmitPrompt
    send_hook_event("beforeSubmitPrompt", dev, repo, conv_id, gen_id, model, branch=branch, prompt_text=prompt_text)
    time.sleep(0.1)

    # 2. afterAgentResponse (planning)
    send_hook_event("afterAgentResponse", dev, repo, conv_id, gen_id, model, branch=branch)
    time.sleep(0.1)

    # 3. PostToolUse × 3-6 (file edits via AI tools)
    for fpath in random.sample(files, min(len(files), random.randint(2, 4))):
        code_sample = f"# AI-generated code for {feature}\ndef {feature.replace('-', '_')}():\n    pass\n"
        send_hook_event(
            "PostToolUse", dev, repo, conv_id, gen_id, model, branch=branch, file_path=fpath, code=code_sample
        )
        time.sleep(0.05)

    # 4. afterFileEdit × 1-2
    for fpath in files[:2]:
        send_hook_event("afterFileEdit", dev, repo, conv_id, gen_id, model, branch=branch, file_path=fpath)
        time.sleep(0.05)

    # 5. Shell execution (run tests)
    send_hook_event("beforeShellExecution", dev, repo, conv_id, gen_id, model, branch=branch)
    time.sleep(0.1)
    send_hook_event("afterShellExecution", dev, repo, conv_id, gen_id, model, branch=branch)
    time.sleep(0.1)

    # 6. Final completion with outcome
    send_hook_event("afterAgentResponse", dev, repo, conv_id, gen_id, model, outcome=outcome, branch=branch)

    return {"conv_id": conv_id, "branch": branch, "outcome": outcome, "intent": intent}


# ── Channel B: MCP Security Tool Calls ───────────────────────────────────────


def run_mcp_secure_intent(dev: dict, repo: dict, task: str) -> dict:
    payload = {
        "task": task,
        "files_touched": [f"src/{repo['feature'].replace('-', '_')}.py", "tests/test_service.py"],
        "repo_signals": {
            "framework": "fastapi" if repo["lang"] == "Python" else "express",
            "auth_style": "jwt",
            "database": "postgres",
            "language": repo["lang"].lower(),
        },
        "project_context": {
            "repo_name": f"{GITHUB_ORG}/{repo['name']}",
            "branch_name": f"feat/{repo['feature']}",
        },
    }
    result = api("/api/v1/mcp_security/intent", payload)
    return result


def run_mcp_plan_check(dev: dict, repo: dict, context_id: str = None) -> dict:
    plan = f"""
    Implementation Plan for {repo["feature"]}:
    1. Add input validation using Pydantic models
    2. Implement repository pattern for DB access
    3. Add JWT authentication middleware
    4. Write unit tests with pytest
    5. Add OpenAPI documentation
    6. Run security scan with bandit
    """
    payload = {"plan": plan.strip()}
    if context_id:
        payload["context_id"] = context_id
    return api("/api/v1/mcp_security/plan_check", payload)


def run_mcp_diff_review(dev: dict, repo: dict) -> dict:
    diff = f"""
diff --git a/src/{repo["feature"].replace("-", "_")}.py b/src/{repo["feature"].replace("-", "_")}.py
index abc1234..def5678 100644
--- a/src/{repo["feature"].replace("-", "_")}.py
+++ b/src/{repo["feature"].replace("-", "_")}.py
@@ -1,10 +1,25 @@
+from typing import Optional
+from pydantic import BaseModel
+import hashlib
+
+class {repo["feature"].replace("-", "_").title().replace("_", "")}Request(BaseModel):
+    data: str
+    user_id: int
+
-def process(data):
-    return data
+def process(request: {repo["feature"].replace("-", "_").title().replace("_", "")}Request) -> dict:
+    if not request.data:
+        raise ValueError("data cannot be empty")
+    hashed = hashlib.sha256(request.data.encode()).hexdigest()
+    return {{"hash": hashed, "user": request.user_id}}
    """
    payload = {
        "diff": diff.strip(),
        "repo_name": f"{GITHUB_ORG}/{repo['name']}",
        "project_context": {
            "repo_name": f"{GITHUB_ORG}/{repo['name']}",
            "branch_name": f"feat/{repo['feature']}",
        },
    }
    return api("/api/v1/mcp_security/diff_review", payload)


# ── Channel C: Real GitHub PRs ────────────────────────────────────────────────


def create_real_pr(repo: dict, dev: dict) -> dict | None:
    """
    Creates a real branch + commit + PR in a test-yash-ct repo.
    The GitHub App webhook fires automatically when the PR is opened,
    which the platform processes into a pr_analysis_run.
    """
    repo_name = repo["name"]
    feature = repo["feature"]
    branch_name = f"feat/{feature}-{uuid.uuid4().hex[:7]}"
    full_repo = f"{GITHUB_ORG}/{repo_name}"

    try:
        # Get default branch SHA
        result = subprocess.run(
            ["gh", "api", f"repos/{full_repo}/git/refs/heads/main", "--jq", ".object.sha"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if result.returncode != 0:
            result = subprocess.run(
                ["gh", "api", f"repos/{full_repo}/git/refs/heads/master", "--jq", ".object.sha"],
                capture_output=True,
                text=True,
                timeout=15,
            )
        base_sha = result.stdout.strip()
        if not base_sha or len(base_sha) < 10:
            log(f"  [PR] Could not get base SHA for {repo_name}")
            return None

        # Create branch
        subprocess.run(
            [
                "gh",
                "api",
                f"repos/{full_repo}/git/refs",
                "-X",
                "POST",
                "-f",
                f"ref=refs/heads/{branch_name}",
                "-f",
                f"sha={base_sha}",
            ],
            capture_output=True,
            timeout=15,
        )

        # Create/update a file on the branch
        lang = repo.get("lang", "Python")
        ext = {"Python": "py", "TypeScript": "ts", "JavaScript": "js", "Java": "java", "HCL": "tf"}.get(lang, "py")
        fname = f"src/{feature.replace('-', '_')}_impl.{ext}"
        content_map = {
            "Python": f'"""AI-assisted implementation of {feature}."""\n\ndef run():\n    pass\n',
            "TypeScript": f"// AI-assisted implementation of {feature}\nexport function run(): void {{}}\n",
            "JavaScript": f"// AI-assisted implementation of {feature}\nfunction run() {{}}\nmodule.exports = {{ run }};\n",
            "Java": f"// AI-assisted implementation of {feature}\npublic class {feature.replace('-', '').title()} {{ public void run() {{}} }}\n",
            "HCL": f'# AI-assisted infra for {feature}\nvariable "{feature.replace("-", "_")}" {{ default = "" }}\n',
        }
        file_content = content_map.get(lang, f"# {feature}\n")
        import base64

        encoded = base64.b64encode(file_content.encode()).decode()

        commit_msg = f"feat: add {feature} implementation via AI-assisted dev session"
        subprocess.run(
            [
                "gh",
                "api",
                f"repos/{full_repo}/contents/{fname}",
                "-X",
                "PUT",
                "-f",
                f"message={commit_msg}",
                "-f",
                f"content={encoded}",
                "-f",
                f"branch={branch_name}",
            ],
            capture_output=True,
            timeout=15,
        )

        # Create PR
        pr_title = f"feat: {feature.replace('-', ' ').title()} ({dev['name']})"
        pr_body = (
            f"## Summary\n\n"
            f"AI-assisted implementation of `{feature}` for `{repo_name}`.\n\n"
            f"**Developer:** {dev['name']} (@{dev['github']})\n"
            f"**Session type:** Cursor + CognitivTrust MCP\n"
            f"**Language:** {lang}\n\n"
            f"## Changes\n- Added `{fname}`\n- Implemented core logic via AI pair programming\n\n"
            f"## Test plan\n- [ ] Unit tests pass\n- [ ] Security scan clean\n"
        )
        pr_result = subprocess.run(
            [
                "gh",
                "pr",
                "create",
                "--repo",
                full_repo,
                "--head",
                branch_name,
                "--base",
                "main",
                "--title",
                pr_title,
                "--body",
                pr_body,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if pr_result.returncode == 0:
            pr_url = pr_result.stdout.strip()
            log(f"  [PR] Created: {pr_url}")
            return {"branch": branch_name, "url": pr_url, "repo": repo_name}
        else:
            # Try master as base
            pr_result2 = subprocess.run(
                [
                    "gh",
                    "pr",
                    "create",
                    "--repo",
                    full_repo,
                    "--head",
                    branch_name,
                    "--base",
                    "master",
                    "--title",
                    pr_title,
                    "--body",
                    pr_body,
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if pr_result2.returncode == 0:
                pr_url = pr_result2.stdout.strip()
                log(f"  [PR] Created: {pr_url}")
                return {"branch": branch_name, "url": pr_url, "repo": repo_name}
            log(f"  [PR] Failed for {repo_name}: {pr_result.stderr[:200]}")
            return None
    except Exception as e:
        log(f"  [PR] Error for {repo_name}: {e}")
        return None


# ── Channel D: Metrics snapshot trigger ──────────────────────────────────────


def trigger_metrics_snapshot():
    """Trigger Celery task to compute metrics snapshots now."""
    r = session.post(f"{BASE_URL}/api/v1/metrics/snapshot", json={"org_id": ORG_ID, "force": True}, timeout=15)
    try:
        return r.json()
    except Exception:
        return {"status": r.status_code}


# ── Main ──────────────────────────────────────────────────────────────────────


def main():
    log("=" * 60)
    log("Real-time Engineering Metrics Seeding")
    log("=" * 60)
    log("")
    log("CHANNELS:")
    log("  A - IDE Hook Events  → agent_traces")
    log("  B - MCP Tool Calls   → agent_traces (mcp_tool_call)")
    log("  C - GitHub PRs       → pr_analysis_runs (via webhook)")
    log("  D - Metrics Snapshot → metrics_snapshots")
    log("")

    created_prs = []
    trace_count = 0
    mcp_count = 0

    # ── Phase 1: Create real GitHub PRs (Channel C) ──────────────────────────
    log("── Phase 1: Creating real GitHub PRs ──")
    pr_repos = random.sample(REPOS, min(len(REPOS), 5))
    for repo in pr_repos:
        dev = random.choice(DEVELOPERS)
        log(f"  Creating PR in {repo['name']} by {dev['name']}...")
        pr = create_real_pr(repo, dev)
        if pr:
            created_prs.append({**pr, "repo_obj": repo, "dev": dev})
        time.sleep(1)

    log(f"  Created {len(created_prs)} real PRs")
    log("")

    # ── Phase 2: IDE Hook sessions (Channel A) ───────────────────────────────
    log("── Phase 2: IDE Hook sessions (Cursor extension events) ──")
    session_scenarios = []

    # 3-5 sessions per repo × 4 repos, cycling through developers
    for repo in REPOS:
        n_sessions = random.randint(3, 6)
        for _ in range(n_sessions):
            dev = random.choice(DEVELOPERS)
            # Find matching PR branch if one was created for this repo
            pr_branch = next((p["branch"] for p in created_prs if p["repo"] == repo["name"]), None)
            log(f"  Session: {dev['name']} on {repo['name']} ({repo['feature']})")
            sess = run_full_dev_session(dev, repo, pr_branch=pr_branch)
            session_scenarios.append(sess)
            trace_count += 7  # approximate events per session
            time.sleep(0.3)

    log(f"  Sent ~{trace_count} hook events across {len(session_scenarios)} sessions")
    log("")

    # ── Phase 3: MCP security tool calls (Channel B) ─────────────────────────
    log("── Phase 3: MCP Security tool calls ──")
    for repo in REPOS:
        dev = random.choice(DEVELOPERS)
        task = f"Implement and secure {repo['feature']} for {repo['name']}"

        log(f"  secure_intent: {repo['name']}")
        intent_result = run_mcp_secure_intent(dev, repo, task)
        context_id = intent_result.get("context_id")
        mcp_count += 1
        time.sleep(0.2)

        log(f"  secure_plan_check: {repo['name']}")
        run_mcp_plan_check(dev, repo, context_id=context_id)
        mcp_count += 1
        time.sleep(0.2)

        log(f"  secure_diff_review: {repo['name']}")
        run_mcp_diff_review(dev, repo)
        mcp_count += 1
        time.sleep(0.3)

    log(f"  Sent {mcp_count} MCP tool call traces")
    log("")

    # ── Phase 4: Add more sessions simulating pre/post PR phases ─────────────
    log("── Phase 4: Pre-PR and Post-PR phase traces ──")
    for pr_info in created_prs:
        repo = pr_info["repo_obj"]
        dev = pr_info["dev"]
        branch = pr_info["branch"]

        # Pre-PR session (exploratory / planning before PR)
        pre_conv = conversation_id()
        pre_gen = generation_id()
        send_hook_event(
            "beforeSubmitPrompt",
            dev,
            repo,
            pre_conv,
            pre_gen,
            branch=branch,
            prompt_text=f"Let me plan the {repo['feature']} implementation before opening the PR",
        )
        send_hook_event("afterAgentResponse", dev, repo, pre_conv, pre_gen, branch=branch, outcome="accepted")
        trace_count += 2

        # Post-PR session (review feedback)
        post_conv = conversation_id()
        post_gen = generation_id()
        send_hook_event(
            "beforeSubmitPrompt",
            dev,
            repo,
            post_conv,
            post_gen,
            branch=branch,
            prompt_text=f"Address code review feedback on {repo['feature']} PR",
        )
        send_hook_event(
            "PostToolUse",
            dev,
            repo,
            post_conv,
            post_gen,
            branch=branch,
            file_path=f"src/{repo['feature'].replace('-', '_')}_impl.py",
        )
        send_hook_event("afterAgentResponse", dev, repo, post_conv, post_gen, branch=branch, outcome="modified")
        trace_count += 3

        time.sleep(0.2)
        log(f"  Pre/post PR traces for {repo['name']}")

    log("")

    # ── Phase 5: Trigger metrics snapshot ────────────────────────────────────
    log("── Phase 5: Triggering metrics snapshot computation ──")
    snap_result = trigger_metrics_snapshot()
    log(f"  Snapshot result: {snap_result}")
    log("")

    # ── Summary ──────────────────────────────────────────────────────────────
    log("=" * 60)
    log("SEEDING COMPLETE")
    log("=" * 60)
    log(f"  Real GitHub PRs created:       {len(created_prs)}")
    log(f"  IDE hook events sent (est):    {trace_count}")
    log(f"  MCP tool call traces:          {mcp_count}")
    log("")
    log("PR URLs:")
    for pr in created_prs:
        log(f"  {pr['url']}")
    log("")
    log("Next steps:")
    log("  1. Wait 30-60s for GitHub webhooks to process")
    log("  2. Open the Engineering Metrics dashboard")
    log("  3. You should see real data across all widgets")

    return {
        "prs": created_prs,
        "sessions": len(session_scenarios),
        "hook_events": trace_count,
        "mcp_calls": mcp_count,
    }


if __name__ == "__main__":
    main()
