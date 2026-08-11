"""Push industry repo fixtures into Azure DevOps."""

from __future__ import annotations

import base64
from typing import Any, Mapping, Optional

from demo_seed.realdata.utils import (
    HttpClient,
    PushResult,
    compact_text,
    idempotency_tag,
    load_pack,
)
from demo_seed.realdata._push_common import require_unless_dry_run, run_cli, token_or_placeholder

ADO_API_VERSION = "7.1"


def _auth_headers(secret: Mapping[str, Any], dry_run: bool) -> dict[str, str]:
    token = token_or_placeholder(
        secret,
        ("token", "pat", "access_token"),
        "Azure DevOps token/PAT",
        dry_run=dry_run,
        env_name="AZURE_DEVOPS_TOKEN",
    )
    if secret.get("auth_mode") == "bearer":
        return {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    encoded = base64.b64encode(f":{token}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {encoded}", "Accept": "application/json"}


def _client(secret: Mapping[str, Any], dry_run: bool) -> HttpClient:
    organization = require_unless_dry_run(secret.get("organization"), "Azure DevOps organization", dry_run=dry_run)
    return HttpClient(
        base_url=f"https://dev.azure.com/{organization}",
        dry_run=dry_run,
        headers={**_auth_headers(secret, dry_run), "Content-Type": "application/json"},
    )


def push(
    industry: str,
    pack: Optional[Mapping[str, Any]] = None,
    secrets: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    **_: Any,
) -> dict[str, Any]:
    """Create/update Azure Repos for an industry pack."""
    pack = pack or load_pack(industry)
    secret = dict(secrets or {})
    result = PushResult(provider="azure_devops", industry=industry, dry_run=dry_run)
    client = _client(secret, dry_run)
    project = require_unless_dry_run(
        secret.get("project") or (pack.get("org") or {}).get("slug"),
        "Azure DevOps project",
        dry_run=dry_run,
        default=industry,
    )

    for repo in (pack.get("repos") or {}).get("repos", []):
        name = repo["name"]
        tag = idempotency_tag(industry, "azure_devops", name)
        result.plan("ensure_repo", project=project, repo=name, tag=tag)
        if dry_run:
            continue
        try:
            repos = client.request_json(
                "GET",
                f"/{project}/_apis/git/repositories",
                params={"api-version": ADO_API_VERSION},
            ).get("value", [])
            existing = next((item for item in repos if item.get("name") == name), None)
            if existing:
                result.record("repo_exists", project=project, repo=name, id=existing.get("id"))
                continue
            created = client.request_json(
                "POST",
                f"/{project}/_apis/git/repositories",
                params={"api-version": ADO_API_VERSION},
                json_body={
                    "name": name,
                    "project": {"name": project},
                    "description": compact_text(str(repo.get("description") or ""), 350),
                },
            )
            result.record("created_repo", project=project, repo=name, id=created.get("id"))
        except Exception as exc:  # pragma: no cover - exercised against live providers
            result.error("ensure_repo", exc, project=project, repo=name)
    return result.as_dict()


def main() -> int:
    return run_cli(
        provider="azure_devops",
        category="version_control",
        push_func=push,
        description="Push demo repository fixtures into Azure DevOps",
    )


if __name__ == "__main__":
    raise SystemExit(main())

