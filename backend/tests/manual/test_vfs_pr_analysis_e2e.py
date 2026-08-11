#!/usr/bin/env python3
"""
VFS PR Analysis E2E Manual Test
================================
Tests the complete zero-clone analysis pipeline against a running Docker stack.

This script exercises the full flow:
  Login → List orgs → Switch org → List projects → Baseline analysis
       → List live PRs → PR analysis → Verify findings → Zero-clone check

All HTTP calls go to the live Docker Compose stack — no mocks.

Usage:
  PLATFORM_URL=http://localhost:8000 \\
  TEST_EMAIL=admin@example.com \\
  TEST_PASSWORD=yourpassword \\
  python backend/tests/manual/test_vfs_pr_analysis_e2e.py

  # Skip long analysis waits and just print what would run:
  python backend/tests/manual/test_vfs_pr_analysis_e2e.py --dry-run

Environment variables:
  PLATFORM_URL        Base URL of the running backend (default: http://localhost:8000)
  TEST_EMAIL          Email address of an existing user (required unless --dry-run)
  TEST_PASSWORD       Password for the user (required unless --dry-run)
  ORG_WORKSPACE_ROOT  Workspace path to inspect for zero-clone assertion
                      (default: /app/workspaces).  Pass the path that is
                      bind-mounted as /organization_workspace inside the
                      container — typically ./volumes/backend/organization_workspace

Exit codes:
  0  All assertions passed
  1  One or more assertions failed, or an unrecoverable error occurred

Notes:
  - The test gracefully skips if no projects or no open PRs exist, so it is
    safe to run against a fresh stack with minimal seed data.
  - All HTTP requests use a 30-second timeout.  PR/baseline analysis polls
    for up to 300 seconds (5 minutes) before declaring a timeout failure.
  - The script requires only the standard library plus `requests`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Callable, Optional

try:
    import requests
except ImportError:
    print("ERROR: 'requests' library is required.  pip install requests")
    sys.exit(1)

# ─────────────────────────────────────────────────────────────────────────────
# Config from environment
# ─────────────────────────────────────────────────────────────────────────────

PLATFORM_URL = os.environ.get("PLATFORM_URL", "http://localhost:8000").rstrip("/")
TEST_EMAIL = os.environ.get("TEST_EMAIL", "")
TEST_PASSWORD = os.environ.get("TEST_PASSWORD", "")
ORG_WORKSPACE_ROOT = os.environ.get("ORG_WORKSPACE_ROOT", "/app/workspaces")

HTTP_TIMEOUT = 30
POLL_TIMEOUT = 300
POLL_INTERVAL = 5

# ─────────────────────────────────────────────────────────────────────────────
# Terminal colours and result tracking
# ─────────────────────────────────────────────────────────────────────────────

PASS = "\033[92m[PASS]\033[0m"
FAIL = "\033[91m[FAIL]\033[0m"
WARN = "\033[93m[WARN]\033[0m"
INFO = "\033[94m[INFO]\033[0m"
STEP = "\033[96m[STEP]\033[0m"

_results: list[tuple[str, bool, Optional[str]]] = []


def step(msg: str) -> None:
    print(f"\n{STEP} {msg}")
    print("  " + "─" * 62)


def check(label: str, ok: bool, detail: str = "") -> bool:
    symbol = PASS if ok else FAIL
    print(f"  {symbol} {label}")
    if not ok and detail:
        print(f"         {detail}")
    _results.append((label, ok, detail if not ok else None))
    return ok


def warn(msg: str) -> None:
    print(f"  {WARN} {msg}")


def info(msg: str) -> None:
    print(f"  {INFO} {msg}")


# ─────────────────────────────────────────────────────────────────────────────
# HTTP helper
# ─────────────────────────────────────────────────────────────────────────────


def api(
    method: str,
    path: str,
    *,
    token: Optional[str] = None,
    json_body: Optional[dict] = None,
    params: Optional[dict] = None,
) -> requests.Response:
    """Make an authenticated API call with a consistent timeout."""
    url = f"{PLATFORM_URL}{path}"
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = requests.request(
        method,
        url,
        headers=headers,
        json=json_body,
        params=params,
        timeout=HTTP_TIMEOUT,
    )
    return resp


# ─────────────────────────────────────────────────────────────────────────────
# Poll helper
# ─────────────────────────────────────────────────────────────────────────────


def poll_until(
    fn: Callable[[], tuple[bool, Any]],
    *,
    timeout: int = POLL_TIMEOUT,
    interval: int = POLL_INTERVAL,
    label: str = "condition",
) -> tuple[bool, Any]:
    """
    Poll `fn` every `interval` seconds until it returns (True, value) or
    `timeout` seconds elapse.

    `fn` must return a tuple (done: bool, value: Any).  `value` is passed
    through on success.  On timeout, returns (False, None).
    """
    deadline = time.time() + timeout
    attempt = 0
    while time.time() < deadline:
        attempt += 1
        try:
            done, value = fn()
        except Exception as exc:
            info(f"  poll attempt {attempt}: exception — {exc}")
            time.sleep(interval)
            continue
        if done:
            return True, value
        elapsed = int(time.time() - (deadline - timeout))
        info(f"  polling {label} … {elapsed}s elapsed (attempt {attempt})")
        time.sleep(interval)
    return False, None


# ─────────────────────────────────────────────────────────────────────────────
# Dry-run mode
# ─────────────────────────────────────────────────────────────────────────────


def dry_run_summary() -> None:
    print(
        f"""
{STEP} DRY RUN — no API calls will be made
  {"─" * 62}
  Target:  {PLATFORM_URL}
  Email:   {TEST_EMAIL or "(not set)"}
  Workspace root check: {ORG_WORKSPACE_ROOT}

  Steps that would execute:
    [STEP 1] Authenticate as {TEST_EMAIL or "<TEST_EMAIL>"}
    [STEP 2] List organisations → pick first
    [STEP 3] Switch to org-scoped JWT
    [STEP 4] List projects → pick first project with repos
    [STEP 5] Trigger baseline analysis → poll until COMPLETED/FAILED
    [STEP 6] Verify baseline output (no codebase_path, has threat_model)
    [STEP 7] List open PRs via /live-prs → pick first
    [STEP 8] Trigger PR analysis → poll until COMPLETED/FAILED
    [STEP 9] Verify PR output (findings non-empty, title+severity present)
    [STEP 10] Zero-clone: assert {ORG_WORKSPACE_ROOT}/repos/ was NOT created
    [STEP 11] Print summary table
"""
    )


# ─────────────────────────────────────────────────────────────────────────────
# Main test body
# ─────────────────────────────────────────────────────────────────────────────


def run_tests() -> int:  # returns exit code
    token: Optional[str] = None
    org: Optional[dict] = None
    project: Optional[dict] = None
    pr_info: Optional[dict] = None

    # ── STEP 1: Authenticate ─────────────────────────────────────────────────
    step("STEP 1 — Authenticating")
    info(f"POST {PLATFORM_URL}/v1/auth/login  ({TEST_EMAIL})")

    try:
        resp = api("POST", "/v1/auth/login", json_body={"email": TEST_EMAIL, "password": TEST_PASSWORD})
        ok = check(
            "Login returns HTTP 200",
            resp.status_code == 200,
            f"status={resp.status_code} body={resp.text[:200]}",
        )
        if not ok:
            print(f"\n  {FAIL} Cannot proceed without a valid token — aborting.\n")
            return _print_summary()

        data = resp.json()
        token = data.get("token")
        check("Response contains JWT token", bool(token), f"keys={list(data.keys())}")
        if not token:
            return _print_summary()

    except requests.RequestException as exc:
        check("Login API reachable", False, str(exc))
        print(f"\n  {FAIL} Stack unreachable at {PLATFORM_URL} — is Docker Compose running?\n")
        return _print_summary()

    # ── STEP 2: List organisations ────────────────────────────────────────────
    step("STEP 2 — Listing organisations")
    try:
        resp = api("GET", "/v1/organizations", token=token)
        check(
            "GET /v1/organizations returns HTTP 200",
            resp.status_code == 200,
            f"status={resp.status_code}",
        )
        orgs = resp.json().get("organizations", [])
        check("At least one organisation exists", len(orgs) > 0, f"got {len(orgs)} orgs")
        if not orgs:
            warn("No organisations found — skipping remaining steps.")
            return _print_summary()
        org = orgs[0]
        info(f"  Using org: {org.get('name')} (slug={org.get('slug')}, id={org.get('id')})")
    except Exception as exc:
        check("List orgs succeeded", False, str(exc))
        return _print_summary()

    # ── STEP 3: Switch to org-scoped token ───────────────────────────────────
    step("STEP 3 — Switching to org-scoped JWT")
    try:
        resp = api("POST", "/v1/auth/switch-org", token=token, json_body={"org_slug": org["slug"]})
        ok = check(
            "POST /v1/auth/switch-org returns HTTP 200",
            resp.status_code == 200,
            f"status={resp.status_code} body={resp.text[:200]}",
        )
        if ok:
            scoped_token = resp.json().get("token")
            check("Org-scoped token returned", bool(scoped_token))
            if scoped_token:
                token = scoped_token
                info(f"  Token now scoped to org_id={org['id']}")
    except Exception as exc:
        check("Switch-org succeeded", False, str(exc))

    # ── STEP 4: List projects ─────────────────────────────────────────────────
    step("STEP 4 — Listing projects")
    try:
        resp = api("GET", "/v1/project-analysis/projects", token=token)
        check(
            "GET /v1/project-analysis/projects returns HTTP 200",
            resp.status_code == 200,
            f"status={resp.status_code}",
        )
        projects = resp.json().get("projects", [])
        check("At least one project exists", len(projects) > 0, f"got {len(projects)} projects")
        if not projects:
            warn("No projects found — skipping analysis steps.")
            return _print_summary()

        # Prefer a project that already has repos attached.
        projects_with_repos = [p for p in projects if p.get("repo_count", 0) > 0]
        if projects_with_repos:
            project = projects_with_repos[0]
        else:
            project = projects[0]
            warn("No project has repos attached — baseline may fail with 400.")

        info(f"  Using project: {project.get('name')} (id={project['id']}, repos={project.get('repo_count', 0)})")
    except Exception as exc:
        check("List projects succeeded", False, str(exc))
        return _print_summary()

    project_id = project["id"]

    # ── STEP 5: Trigger baseline analysis ────────────────────────────────────
    step("STEP 5 — Triggering baseline analysis")
    job_id: Optional[str] = None
    try:
        resp = api("POST", f"/v1/project-analysis/projects/{project_id}/run", token=token)
        triggered_ok = check(
            "POST /run returns HTTP 200 or 409 (already running)",
            resp.status_code in (200, 409),
            f"status={resp.status_code} body={resp.text[:300]}",
        )
        body = resp.json()
        if resp.status_code == 409:
            warn("Baseline already running (409) — polling existing run.")
            # Extract job_id from existing run or fall back to DB-based polling.
            job_id = body.get("job_id")
        elif triggered_ok:
            job_id = body.get("job_id")
            info(f"  Queued baseline — job_id={job_id}")

        check("job_id present in response", bool(job_id), f"body keys: {list(body.keys())}")

    except Exception as exc:
        check("Trigger baseline succeeded", False, str(exc))

    # ── Poll baseline until done ──────────────────────────────────────────────
    baseline_state: Optional[str] = None
    if job_id:
        info(f"  Polling baseline status (timeout={POLL_TIMEOUT}s) …")

        def _poll_baseline() -> tuple[bool, str]:
            r = api(
                "GET",
                f"/v1/project-analysis/projects/{project_id}/run/status",
                token=token,
                params={"job_id": job_id},
            )
            if r.status_code != 200:
                return False, r.status_code
            state = r.json().get("state", "UNKNOWN")
            if state in ("SUCCESS", "FAILED"):
                return True, state
            return False, state

        done, baseline_state = poll_until(
            _poll_baseline,
            timeout=POLL_TIMEOUT,
            interval=POLL_INTERVAL,
            label="baseline",
        )
        check(
            f"Baseline analysis completed within {POLL_TIMEOUT}s",
            done,
            f"last state={baseline_state}",
        )
        check(
            "Baseline state is SUCCESS (not FAILED)",
            baseline_state == "SUCCESS",
            f"state={baseline_state}",
        )
    else:
        warn("No job_id — skipping baseline poll.")

    # ── STEP 6: Verify baseline output ───────────────────────────────────────
    step("STEP 6 — Verifying baseline output")
    try:
        resp = api("GET", f"/v1/project-analysis/projects/{project_id}/baseline/latest", token=token)
        check(
            "GET /baseline/latest returns HTTP 200",
            resp.status_code == 200,
            f"status={resp.status_code}",
        )
        baseline_data = resp.json().get("baseline")
        check("Baseline record is non-null", baseline_data is not None)

        if baseline_data:
            # Zero-clone check: no 'codebase_path' references in the JSON blob.
            baseline_str = json.dumps(baseline_data)
            check(
                "No 'codebase_path' reference in baseline output (zero-clone)",
                "codebase_path" not in baseline_str,
                "'codebase_path' found in baseline JSON — possible disk clone leak",
            )
            # Content sanity checks
            check(
                "Baseline has 'threat_model' field",
                "threat_model" in baseline_data,
                f"keys={list(baseline_data.keys())}",
            )
            check(
                "Baseline has 'version' field",
                "version" in baseline_data,
                f"keys={list(baseline_data.keys())}",
            )
    except Exception as exc:
        check("Fetch baseline/latest succeeded", False, str(exc))

    # ── STEP 7: List open PRs ─────────────────────────────────────────────────
    step("STEP 7 — Listing open PRs (live from VCS)")
    try:
        resp = api(
            "GET",
            f"/v1/project-analysis/projects/{project_id}/live-prs",
            token=token,
            params={"state": "open"},
        )
        check(
            "GET /live-prs returns HTTP 200",
            resp.status_code == 200,
            f"status={resp.status_code} body={resp.text[:300]}",
        )
        live_data = resp.json()
        prs = live_data.get("prs", [])
        vcs_connected = live_data.get("vcs_connected", False)

        check("VCS is connected", vcs_connected, "vcs_connected=False — check GitHub/AzureDevOps integration")

        if not prs:
            warn("No open PRs found in the VCS — skipping PR analysis steps.")
            # Still run zero-clone check.
        else:
            pr_info = prs[0]
            info(
                f"  Using PR #{pr_info.get('number')} "
                f"({pr_info.get('repo_full_name')}) — {pr_info.get('title', '')[:60]}"
            )
            check("PR has 'number' field", "number" in pr_info)
            check("PR has 'repo_full_name' field", "repo_full_name" in pr_info)
            check("PR has 'html_url' field", "html_url" in pr_info)
    except Exception as exc:
        check("List live-prs succeeded", False, str(exc))

    # ── STEP 8: Trigger PR analysis ───────────────────────────────────────────
    pr_run_status: Optional[str] = None
    pr_number: Optional[int] = None

    if pr_info:
        step("STEP 8 — Triggering PR analysis")
        pr_number = pr_info["number"]
        try:
            payload = {
                "repo_full_name": pr_info.get("repo_full_name", ""),
                "pr_url": pr_info.get("html_url", ""),
                "pr_title": pr_info.get("title"),
                "pr_author": pr_info.get("author") or pr_info.get("user", {}).get("login"),
                "base_branch": pr_info.get("base_branch") or pr_info.get("base", {}).get("ref", "main"),
                "head_sha": pr_info.get("head_sha") or pr_info.get("head", {}).get("sha"),
            }
            resp = api(
                "POST",
                f"/v1/project-analysis/projects/{project_id}/prs/{pr_number}/analyze",
                token=token,
                json_body=payload,
            )
            ok = check(
                "POST /prs/{pr_number}/analyze returns HTTP 202 or 409",
                resp.status_code in (202, 409),
                f"status={resp.status_code} body={resp.text[:300]}",
            )
            if resp.status_code == 409:
                warn("PR analysis already running or completed for this SHA (409) — polling existing.")
            elif ok:
                pr_body = resp.json()
                info(f"  Dispatched PR analysis — status={pr_body.get('status')} task={pr_body.get('celery_task_id')}")

        except Exception as exc:
            check("Trigger PR analysis succeeded", False, str(exc))

        # ── Poll PR analysis until done ───────────────────────────────────────
        info(f"  Polling PR analysis status (timeout={POLL_TIMEOUT}s) …")

        def _poll_pr() -> tuple[bool, str]:
            r = api(
                "GET",
                f"/v1/project-analysis/projects/{project_id}/prs/status",
                token=token,
            )
            if r.status_code != 200:
                return False, str(r.status_code)
            pr_rows = r.json().get("prs", [])
            matching = [row for row in pr_rows if row.get("pr_number") == pr_number]
            if not matching:
                return False, "NOT_FOUND"
            current_status = matching[0].get("status", "UNKNOWN")
            if current_status in ("COMPLETED", "FAILED"):
                return True, current_status
            return False, current_status

        done, pr_run_status = poll_until(
            _poll_pr,
            timeout=POLL_TIMEOUT,
            interval=POLL_INTERVAL,
            label="PR analysis",
        )
        check(
            f"PR analysis completed within {POLL_TIMEOUT}s",
            done,
            f"last status={pr_run_status}",
        )
        check(
            "PR analysis status is COMPLETED (not FAILED)",
            pr_run_status == "COMPLETED",
            f"status={pr_run_status}",
        )

        # ── STEP 9: Verify /prs/status response fields ─────────────────────
        step("STEP 9 — Verifying PR status response fields")
        try:
            resp = api(
                "GET",
                f"/v1/project-analysis/projects/{project_id}/prs/status",
                token=token,
            )
            check(
                "GET /prs/status returns HTTP 200",
                resp.status_code == 200,
                f"status={resp.status_code}",
            )
            pr_rows = resp.json().get("prs", [])
            matching = [row for row in pr_rows if row.get("pr_number") == pr_number]
            check(
                f"PR #{pr_number} is present in /prs/status",
                len(matching) > 0,
                f"found {len(pr_rows)} rows, none matched pr_number={pr_number}",
            )
            if matching:
                row = matching[0]
                check(
                    "'repo_full_name' is present in /prs/status row",
                    bool(row.get("repo_full_name")),
                    f"row keys: {list(row.keys())}",
                )
                check(
                    "'status' field present in /prs/status row",
                    "status" in row,
                    f"row keys: {list(row.keys())}",
                )
        except Exception as exc:
            check("Fetch /prs/status succeeded", False, str(exc))

        # ── Verify PR findings ─────────────────────────────────────────────
        step("STEP 9b — Verifying PR analysis findings")
        try:
            resp = api(
                "GET",
                f"/v1/project-analysis/projects/{project_id}/pr-analysis/prs/{pr_number}",
                token=token,
            )
            ok = check(
                f"GET /pr-analysis/prs/{pr_number} returns HTTP 200",
                resp.status_code == 200,
                f"status={resp.status_code} body={resp.text[:200]}",
            )
            if ok:
                assessment = resp.json().get("assessment", {})
                check("Assessment object is present", bool(assessment))

                findings = assessment.get("findings", [])
                check(
                    "Findings list is non-empty",
                    len(findings) > 0,
                    f"findings list has {len(findings)} items",
                )

                if findings:
                    first = findings[0]
                    check(
                        "First finding has 'title' field",
                        "title" in first,
                        f"finding keys: {list(first.keys())}",
                    )
                    check(
                        "First finding has 'severity' field",
                        "severity" in first,
                        f"finding keys: {list(first.keys())}",
                    )

                # No codebase_path in assessment JSON
                assessment_str = json.dumps(assessment)
                check(
                    "No 'codebase_path' in PR assessment (zero-clone)",
                    "codebase_path" not in assessment_str,
                    "'codebase_path' string found in assessment JSON",
                )
        except Exception as exc:
            check("Fetch PR assessment succeeded", False, str(exc))
    else:
        warn("Skipped PR analysis steps (no open PRs found).")

    # ── STEP 10: Zero-clone filesystem check ──────────────────────────────────
    step("STEP 10 — Zero-clone filesystem assertion")
    repos_dir = os.path.join(ORG_WORKSPACE_ROOT, "repos")
    if os.path.isdir(ORG_WORKSPACE_ROOT):
        exists = os.path.isdir(repos_dir)
        check(
            f"No 'repos/' directory under workspace root ({ORG_WORKSPACE_ROOT})",
            not exists,
            f"{repos_dir} exists — the zero-clone guarantee may be broken",
        )
        if not exists:
            info(f"  Workspace root ({ORG_WORKSPACE_ROOT}) has no repos/ — zero-clone confirmed.")
    else:
        warn(
            f"ORG_WORKSPACE_ROOT={ORG_WORKSPACE_ROOT} not found locally — "
            "skipping filesystem check.  "
            "Set ORG_WORKSPACE_ROOT to the host bind-mount path "
            "(e.g. ./volumes/backend/organization_workspace)."
        )

    return _print_summary()


# ─────────────────────────────────────────────────────────────────────────────
# Summary printer
# ─────────────────────────────────────────────────────────────────────────────


def _print_summary() -> int:
    passed = sum(1 for _, ok, _ in _results if ok)
    failed = sum(1 for _, ok, _ in _results if not ok)
    total = len(_results)

    print(f"\n{'─' * 66}")
    print(f"  SUMMARY  |  total={total}  {PASS} passed={passed}  {FAIL} failed={failed}")
    print(f"{'─' * 66}")

    if failed:
        print("\n  Failed assertions:")
        for label, ok, detail in _results:
            if not ok:
                print(f"    {FAIL} {label}")
                if detail:
                    print(f"         {detail}")
        print()
        return 1

    print(f"\n  {PASS} All {total} assertions passed — VFS PR analysis pipeline is fully operational.\n")
    return 0


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what the test would do without making any API calls.",
    )
    args = parser.parse_args()

    if args.dry_run:
        dry_run_summary()
        sys.exit(0)

    if not TEST_EMAIL or not TEST_PASSWORD:
        print(
            f"{FAIL} TEST_EMAIL and TEST_PASSWORD must be set.\n"
            "  Example:\n"
            "    PLATFORM_URL=http://localhost:8000 \\\n"
            "    TEST_EMAIL=admin@example.com \\\n"
            "    TEST_PASSWORD=yourpassword \\\n"
            "    python backend/tests/manual/test_vfs_pr_analysis_e2e.py"
        )
        sys.exit(1)

    print(f"\n{'═' * 66}")
    print("  VFS PR Analysis — End-to-End Manual Test")
    print(f"  Target: {PLATFORM_URL}")
    print(f"  User:   {TEST_EMAIL}")
    print(f"{'═' * 66}")

    exit_code = run_tests()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
