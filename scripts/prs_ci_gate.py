#!/usr/bin/env python3
"""Call the platform PRS CI gate and exit non-zero when blocked.

Typical CI usage:
  PRS_PLATFORM_CI_TOKEN=... python scripts/prs_ci_gate.py \
    --api-base https://api.example.com \
    --org-id 42 \
    --repo-full-name owner/repo \
    --pr-number 123 \
    --base-branch main \
    --head-sha "$GITHUB_SHA"
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evaluate the platform PRS CI gate.")
    parser.add_argument("--api-base", default=os.getenv("API_BASE", "http://localhost:8000"))
    parser.add_argument("--token", default=os.getenv("PRS_PLATFORM_CI_TOKEN", ""))
    parser.add_argument("--org-id", type=int, default=int(os.getenv("PRS_PLATFORM_CI_ORG_ID", "0")))
    parser.add_argument("--project-id", default=os.getenv("PRS_PLATFORM_CI_PROJECT_ID"))
    parser.add_argument("--change-id", default=os.getenv("PRS_PLATFORM_CI_CHANGE_ID"))
    parser.add_argument("--repo-full-name", default=os.getenv("GITHUB_REPOSITORY"))
    parser.add_argument("--pr-number", type=int, default=int(os.getenv("PRS_PLATFORM_CI_PR_NUMBER", "0") or "0"))
    parser.add_argument("--base-branch", default=os.getenv("GITHUB_BASE_REF") or os.getenv("PRS_PLATFORM_CI_BASE_BRANCH"))
    parser.add_argument("--head-sha", default=os.getenv("GITHUB_SHA") or os.getenv("PRS_PLATFORM_CI_HEAD_SHA"))
    parser.add_argument("--threshold", type=int, default=None)
    return parser


def _require(value: object, label: str) -> object:
    if value in (None, "", 0):
        raise SystemExit(f"missing required value: {label}")
    return value


def main() -> int:
    args = _parser().parse_args()
    token = str(_require(args.token, "--token or PRS_PLATFORM_CI_TOKEN"))
    org_id = int(_require(args.org_id, "--org-id or PRS_PLATFORM_CI_ORG_ID"))

    if not args.change_id:
        _require(args.repo_full_name, "--repo-full-name or GITHUB_REPOSITORY")
        _require(args.pr_number, "--pr-number or PRS_PLATFORM_CI_PR_NUMBER")

    payload = {
        "org_id": org_id,
        "project_id": args.project_id,
        "change_id": args.change_id,
        "repo_full_name": args.repo_full_name,
        "pr_number": args.pr_number or None,
        "base_branch": args.base_branch,
        "head_sha": args.head_sha,
        "score_threshold": args.threshold,
    }
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{args.api_base.rstrip('/')}/v1/prs/ci/gate",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"PRS gate request failed: HTTP {exc.code} {detail}", file=sys.stderr)
        return 2
    except urllib.error.URLError as exc:
        print(f"PRS gate request failed: {exc.reason}", file=sys.stderr)
        return 2

    summary = result.get("summary") or result.get("reason") or "PRS gate completed."
    print(
        f"PRS CI gate: {'PASS' if result.get('allowed') else 'BLOCK'} "
        f"score={result.get('score')} threshold={result.get('threshold')} "
        f"verdict={result.get('gate_recommendation')}"
    )
    print(summary)
    return 0 if result.get("allowed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
