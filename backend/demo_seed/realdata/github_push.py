"""Push industry repo fixtures into GitHub."""

from __future__ import annotations

import base64
from typing import Any, Mapping, Optional

from demo_seed.realdata.utils import (
    HttpClient,
    PushResult,
    compact_text,
    idempotency_tag,
    load_pack,
    require,
)
from demo_seed.realdata._push_common import run_cli, token_or_placeholder

GITHUB_API = "https://api.github.com"


def _client(secret: Mapping[str, Any], dry_run: bool) -> HttpClient:
    token = token_or_placeholder(secret, ("token", "pat", "access_token"), "GitHub token", dry_run=dry_run, env_name="GITHUB_TOKEN")
    return HttpClient(
        base_url=secret.get("api_base_url") or GITHUB_API,
        dry_run=dry_run,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )


def _readme(repo: Mapping[str, Any], industry: str, tag: str) -> str:
    files = "\n".join(f"- `{path}`" for path in repo.get("typical_files") or [])
    return (
        f"# {repo.get('name')}\n\n"
        f"{compact_text(str(repo.get('description') or 'Demo repository fixture.'), 1200)}\n\n"
        f"- Industry pack: `{industry}`\n"
        f"- Primary initiative: `{repo.get('primary_initiative', '')}`\n"
        f"- Demo tag: `{tag}`\n\n"
        f"## Typical Files\n\n{files}\n"
    )


def push(
    industry: str,
    pack: Optional[Mapping[str, Any]] = None,
    secrets: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    **_: Any,
) -> dict[str, Any]:
    """Create/update GitHub repos and deterministic demo README branches."""
    pack = pack or load_pack(industry)
    secret = dict(secrets or {})
    result = PushResult(provider="github", industry=industry, dry_run=dry_run)
    client = _client(secret, dry_run)
    org = secret.get("org") or (pack.get("org") or {}).get("github_org") or (pack.get("org") or {}).get("slug")
    if not dry_run:
        require(str(org or ""), "GitHub org")
    org = str(org or f"{industry}-demo")

    for repo in (pack.get("repos") or {}).get("repos", []):
        name = repo["name"]
        full_name = repo.get("full_name") or f"{org}/{name}"
        tag = idempotency_tag(industry, "github", name)
        branch = f"ct-demo/{industry}/{repo.get('primary_initiative', repo['id'])}".replace("_", "-")
        result.plan("ensure_repo", repo=full_name, tag=tag, branch=branch)
        if dry_run:
            continue
        try:
            existing = client.request_json("GET", f"/repos/{full_name}", allowed_status=(200, 404))
            if existing.get("message") == "Not Found":
                created = client.request_json(
                    "POST",
                    f"/orgs/{org}/repos",
                    json_body={
                        "name": name,
                        "description": compact_text(str(repo.get("description") or ""), 350),
                        "private": bool(secret.get("private", True)),
                        "auto_init": True,
                    },
                )
                result.record("created_repo", repo=created.get("full_name", full_name))
            else:
                client.request_json(
                    "PATCH",
                    f"/repos/{full_name}",
                    json_body={"description": compact_text(str(repo.get("description") or ""), 350)},
                )
                result.record("updated_repo", repo=full_name)

            readme_bytes = _readme(repo, industry, tag).encode("utf-8")
            path = "README.md"
            current = client.request_json(
                "GET",
                f"/repos/{full_name}/contents/{path}",
                params={"ref": secret.get("default_branch", "main")},
                allowed_status=(200, 404),
            )
            body = {
                "message": f"{tag} seed repository metadata",
                "content": base64.b64encode(readme_bytes).decode("ascii"),
                "branch": secret.get("default_branch", "main"),
            }
            if current.get("sha"):
                body["sha"] = current["sha"]
            client.request_json("PUT", f"/repos/{full_name}/contents/{path}", json_body=body)
            result.record("upserted_readme", repo=full_name, path=path)
        except Exception as exc:  # pragma: no cover - exercised against live providers
            result.error("ensure_repo", exc, repo=full_name)
    return result.as_dict()


def main() -> int:
    return run_cli(
        provider="github",
        category="version_control",
        push_func=push,
        description="Push demo repository fixtures into GitHub",
    )


if __name__ == "__main__":
    raise SystemExit(main())

