#!/usr/bin/env python3
"""Demo account provisioner — called by setup-demo-account.sh.

Handles platform, GitHub, governance, and Slack setup via HTTP APIs.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = SCRIPT_DIR / "templates"
DEFAULT_POLICIES = TEMPLATES_DIR / "policies.json"
DEFAULT_GOV_CONFIG = TEMPLATES_DIR / "governance-config.json"
SLACK_APP_MANIFEST = TEMPLATES_DIR / "slack-app-manifest.json"
DEFAULT_SLACK_CHANNEL_NAME = "cognitivtrust-demo"


# ---------------------------------------------------------------------------
# HTTP helper
# ---------------------------------------------------------------------------


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


class ApiClient:
    def __init__(self, base_url: str, token: str = "", dry_run: bool = False, insecure: bool = False):
        self.base = base_url.rstrip("/")
        self.token = token
        self.dry_run = dry_run
        self._ctx = ssl._create_unverified_context() if insecure else None

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict | list | None = None,
        params: dict | None = None,
        token: str | None = None,
    ) -> Any:
        url = f"{self.base}{path}"
        if params:
            qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
            url = f"{url}?{qs}"

        headers = {"Accept": "application/json"}
        use_token = token if token is not None else self.token
        if use_token:
            headers["Authorization"] = f"Bearer {use_token}"

        data = None
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        if self.dry_run:
            print(f"  [dry-run] {method} {url}")
            if json_body is not None:
                print(f"            body: {json.dumps(json_body)[:200]}...")
            return {}

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, context=self._ctx, timeout=120) as resp:
                raw = resp.read().decode("utf-8")
                if not raw:
                    return {}
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise ApiError(f"{method} {path} failed: HTTP {exc.code}", exc.code, body) from exc


# ---------------------------------------------------------------------------
# State (idempotency)
# ---------------------------------------------------------------------------


@dataclass
class ProvisionState:
    email: str
    steps: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    manual_steps: list[dict[str, str]] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path, email: str) -> ProvisionState:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls(email=email, steps=data.get("steps", {}), errors=data.get("errors", []))
        return cls(email=email)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "email": self.email,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "steps": self.steps,
            "errors": self.errors,
            "manual_steps": self.manual_steps,
        }
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def done(self, key: str) -> bool:
        return bool(self.steps.get(key, {}).get("status") == "ok")

    def mark(self, key: str, **info: Any) -> None:
        self.steps[key] = {"status": "ok", **info}


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def slug_from_email(email: str) -> str:
    local = email.split("@")[0].lower()
    local = re.sub(r"[^a-z0-9]+", "-", local).strip("-")
    return local[:40] or "demo-user"


def demo_github_org_name(email: str, prefix: str = "demo") -> str:
    """GitHub org login: demo-<username>, max 39 chars."""
    base = slug_from_email(email)
    name = f"{prefix}-{base}"
    return name[:39]


def load_json_file(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def slack_api(
    bot_token: str,
    method: str,
    api_method: str,
    *,
    params: dict | None = None,
    json_body: dict | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Call Slack Web API (https://api.slack.com/methods)."""
    url = f"https://slack.com/api/{api_method}"
    if params:
        qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        url = f"{url}?{qs}"

    headers = {
        "Authorization": f"Bearer {bot_token}",
        "Accept": "application/json",
    }
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"

    if dry_run:
        print(f"  [dry-run] Slack {method} {api_method}")
        return {"ok": True}

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise ApiError(f"Slack {api_method}: HTTP {exc.code}", exc.code, err_body) from exc


def _slack_connection_status(api: ApiClient, org_token: str) -> dict[str, Any]:
    try:
        meta = api.request("GET", "/v1/plugins/slack", token=org_token)
    except ApiError:
        return {}
    return meta.get("connection") or {}


def _resolve_slack_notification_target(env: dict) -> str:
    """Channel ID (C…) or name (#cognitivtrust-demo)."""
    channel_id = (env.get("SLACK_NOTIFICATION_CHANNEL") or "").strip()
    if channel_id:
        return channel_id
    channel_name = (env.get("SLACK_NOTIFICATION_CHANNEL_NAME") or DEFAULT_SLACK_CHANNEL_NAME).strip()
    return channel_name.lstrip("#")


def _slack_manual_instructions(env: dict, org_id: int | None, api: ApiClient, org_token: str) -> str:
    manifest_hint = (
        f"App manifest template: {SLACK_APP_MANIFEST}\n"
        "  1. api.slack.com/apps → Create New App → From an app manifest\n"
        "  2. Paste the manifest JSON, install to your demo workspace\n"
        "  3. Copy the Bot User OAuth Token (xoxb-…) into SLACK_BOT_TOKEN\n"
    )
    oauth_hint = ""
    if org_id and org_token:
        try:
            resp = api.request(
                "GET",
                f"/v1/plugins/slack/oauth/install?org_id={org_id}",
                token=org_token,
            )
            oauth_url = (resp.get("url") or "").strip()
            if oauth_url:
                oauth_hint = f"\nOAuth install URL (open while logged in as demo user):\n  {oauth_url}\n"
        except ApiError:
            pass

    return (
        f"{manifest_hint}"
        f"{oauth_hint}"
        "\nFor fully automated demos, set in scripts/demo-account/.env:\n"
        "  SLACK_BOT_TOKEN=xoxb-...\n"
        f"  SLACK_NOTIFICATION_CHANNEL_NAME={DEFAULT_SLACK_CHANNEL_NAME}\n"
        "  # or SLACK_NOTIFICATION_CHANNEL=C0123ABCDEF\n"
        "\nCreate the public channel first (e.g. #cognitivtrust-demo) or use general."
    )


def github_api(token: str, method: str, path: str, body: dict | None = None, dry_run: bool = False) -> Any:
    url = f"https://api.github.com{path}"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    data = json.dumps(body).encode("utf-8") if body is not None else None
    if body is not None:
        headers["Content-Type"] = "application/json"

    if dry_run:
        print(f"  [dry-run] GitHub {method} {path}")
        return {}

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise ApiError(f"GitHub {method} {path}: HTTP {exc.code}", exc.code, err_body) from exc


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------


def step_platform_admin_token(api: ApiClient, env: dict) -> str:
    jwt = (env.get("PLATFORM_ADMIN_JWT") or "").strip()
    if jwt:
        return jwt
    email = env.get("PLATFORM_ADMIN_EMAIL", "").strip()
    password = env.get("PLATFORM_ADMIN_PASSWORD", "").strip()
    if not email or not password:
        raise ApiError(
            "Set PLATFORM_ADMIN_JWT or PLATFORM_ADMIN_EMAIL + PLATFORM_ADMIN_PASSWORD"
        )
    resp = api.request("POST", "/v1/auth/login", json_body={"email": email, "password": password})
    token = resp.get("token")
    if not token:
        raise ApiError("Platform admin login did not return a token")
    return token


def _generate_password() -> str:
    import secrets

    return secrets.token_urlsafe(16)


def step_platform_user_and_org(
    api: ApiClient,
    admin_token: str,
    email: str,
    state: ProvisionState,
    env: dict,
) -> tuple[int, int, str | None]:
    """Returns (user_id, org_id, generated_password)."""
    org_slug = re.sub(r"[^a-z0-9-]", "", demo_github_org_name(email))[:50]
    org_name = f"Demo — {email.split('@')[0]}"

    generated_password: str | None = state.steps.get("platform_user", {}).get("password")
    if env.get("DEMO_USER_PASSWORD"):
        generated_password = env["DEMO_USER_PASSWORD"].strip()

    # User
    user_id: int | None = None
    if state.done("platform_user"):
        user_id = int(state.steps["platform_user"]["user_id"])
        generated_password = state.steps["platform_user"].get("password") or generated_password
    else:
        create_body: dict[str, Any] = {
            "email": email,
            "user_name": slug_from_email(email),
            "auth_provider": "password",
        }
        if env.get("DEMO_GENERATE_PASSWORD", "true").lower() in ("1", "true", "yes"):
            if not generated_password:
                generated_password = _generate_password()
            create_body["password"] = generated_password

        try:
            created = api.request(
                "POST",
                "/v1/platform-admin/users",
                json_body=create_body,
                token=admin_token,
            )
            user_id = int(created["id"])
            state.mark(
                "platform_user",
                user_id=user_id,
                created=True,
                password=generated_password,
            )
        except ApiError as exc:
            if exc.status == 409:
                # Existing user — look up via list (best effort)
                users = api.request(
                    "GET",
                    "/v1/platform-admin/users",
                    params={"search": email, "limit": 5},
                    token=admin_token,
                )
                found = None
                for u in users.get("users", []):
                    if (u.get("email") or "").lower() == email.lower():
                        found = u
                        break
                if not found:
                    raise ApiError(f"User exists but could not resolve id for {email}") from exc
                user_id = int(found["id"])
                state.mark("platform_user", user_id=user_id, created=False)
            else:
                raise

    assert user_id is not None

    # Org — use self-service POST /v1/organizations so default roles & subscription are created
    org_id: int | None = None
    if state.done("platform_org"):
        org_id = int(state.steps["platform_org"]["org_id"])
    else:
        if not generated_password:
            raise ApiError(
                "DEMO_USER_PASSWORD or DEMO_GENERATE_PASSWORD required to create org "
                "(org creation uses the demo user's JWT)"
            )
        user_token = mint_org_token(api, email, generated_password, org_slug=None)

        try:
            org = api.request(
                "POST",
                "/v1/organizations",
                json_body={"name": org_name, "slug": org_slug, "description": "CognitivTrust demo org"},
                token=user_token,
            )
            org_id = int(org["id"])
            state.mark("platform_org", org_id=org_id, slug=org_slug, name=org_name)
        except ApiError as exc:
            if exc.status == 409:
                # User may already own an org with this slug — resolve via admin list
                orgs = api.request(
                    "GET",
                    "/v1/platform-admin/organizations",
                    params={"search": org_slug, "limit": 20},
                    token=admin_token,
                )
                for o in orgs.get("organizations", []):
                    if o.get("slug") == org_slug:
                        org_id = int(o["id"])
                        state.mark("platform_org", org_id=org_id, slug=org_slug, name=org_name)
                        break
                if org_id is None:
                    raise
            else:
                raise

    assert org_id is not None
    return user_id, org_id, generated_password


def step_github(
    token: str,
    email: str,
    state: ProvisionState,
    env: dict,
    dry_run: bool,
) -> None:
    gh_org = env.get("GITHUB_DEMO_ORG") or demo_github_org_name(email)
    source_org = env.get("GITHUB_SOURCE_ORG", "cognitivtrust").strip()
    repos_raw = env.get("GITHUB_DEMO_REPOS", "").strip()
    if repos_raw:
        repos = [r.strip() for r in repos_raw.split(",") if r.strip()]
    else:
        repos = ["brain-payment-api", "brain-demo-platform", "Test-repo"]

    state.steps.setdefault("github", {})
    state.steps["github"]["org_login"] = gh_org

    # 1. Check org exists
    org_exists = False
    if state.done("github_org"):
        org_exists = True
    else:
        try:
            github_api(token, "GET", f"/orgs/{gh_org}", dry_run=dry_run)
            org_exists = True
            state.mark("github_org", login=gh_org)
        except ApiError as exc:
            if exc.status == 404:
                org_exists = False
            else:
                raise

    if not org_exists:
        manual = {
            "id": "github_create_org",
            "title": "Create GitHub organization (manual)",
            "reason": "GitHub does not provide a public API to create organizations.",
            "instructions": (
                f"1. Open https://github.com/account/organizations/new\n"
                f"2. Organization account name: `{gh_org}`\n"
                f"3. Complete billing/plan selection\n"
                f"4. Re-run: ./scripts/setup-demo-account.sh --email {email} --resume"
            ),
        }
        state.manual_steps.append(manual)
        print("\n" + "=" * 72)
        print("MANUAL STEP REQUIRED: Create GitHub organization")
        print("=" * 72)
        print(manual["instructions"])
        print("=" * 72 + "\n")
        return

    # 2. Invite user as org admin (closest to owner via API)
    if not state.done("github_invite"):
        try:
            github_api(
                token,
                "POST",
                f"/orgs/{gh_org}/invitations",
                body={"email": email, "role": "admin"},
                dry_run=dry_run,
            )
            state.mark("github_invite", email=email, role="admin")
        except ApiError as exc:
            if exc.status == 422 and "already" in (exc.body or "").lower():
                state.mark("github_invite", email=email, skipped="already_member_or_pending")
            else:
                raise

    # 3. Fork repos
    forked: list[str] = list(state.steps.get("github_forks", {}).get("repos", []))
    for repo in repos:
        full_name = f"{gh_org}/{repo}"
        if full_name in forked:
            continue
        try:
            github_api(
                token,
                "POST",
                f"/repos/{source_org}/{repo}/forks",
                body={"organization": gh_org, "default_branch_only": True},
                dry_run=dry_run,
            )
            forked.append(full_name)
            print(f"    forked {source_org}/{repo} → {gh_org}/{repo}")
        except ApiError as exc:
            if exc.status == 422:
                # Already exists
                forked.append(full_name)
                print(f"    skip fork (exists): {full_name}")
            else:
                raise
    state.mark("github_forks", repos=forked)

    # 4. GitHub App install — cannot complete without user; record URL
    app_slug = env.get("GITHUB_APP_SLUG", "cognitivtrust").strip()
    install_url = f"https://github.com/apps/{app_slug}/installations/new"
    try:
        org_meta = github_api(token, "GET", f"/orgs/{gh_org}", dry_run=dry_run)
        org_numeric_id = org_meta.get("id")
        if org_numeric_id:
            install_url = (
                f"https://github.com/apps/{app_slug}/installations/new"
                f"?target_id={org_numeric_id}&target_type=Organization"
            )
    except ApiError:
        pass

    state.steps["github_app_install_url"] = install_url

    installation_id = (env.get("GITHUB_INSTALLATION_ID") or "").strip()
    if installation_id and not state.done("github_app_linked"):
        # Linking happens from platform — stored for operator to run with org JWT
        state.steps["github_installation_id"] = installation_id

    if not state.done("github_app_linked") and not installation_id:
        state.manual_steps.append(
            {
                "id": "github_app_install",
                "title": "Install CognitivTrust GitHub App (manual)",
                "reason": "GitHub App installation requires org-owner consent in the browser.",
                "instructions": (
                    f"1. Open (as org owner): {install_url}\n"
                    f"2. Select organization `{gh_org}` and grant access to the forked repos\n"
                    f"3. In the platform: Settings → Integrations → GitHub → link installation\n"
                    f"   Or re-run this script with GITHUB_INSTALLATION_ID set after install."
                ),
            }
        )


def step_governance(
    api: ApiClient,
    org_token: str,
    state: ProvisionState,
    policies_path: Path,
    gov_config_path: Path,
) -> None:
    policies = load_json_file(policies_path)
    gov_config = load_json_file(gov_config_path)

    existing_by_name: dict[str, int] = {}
    if not state.done("governance_policies"):
        try:
            listed = api.request("GET", "/v1/governance/policies", token=org_token, params={"active_only": "false"})
            for p in listed if isinstance(listed, list) else []:
                existing_by_name[p.get("name", "")] = int(p["id"])
        except ApiError:
            listed = []

    policy_ids: dict[str, int] = dict(state.steps.get("governance_policies", {}).get("ids", {}))
    for spec in policies:
        name = spec["name"]
        if name in policy_ids or name in existing_by_name:
            policy_ids[name] = policy_ids.get(name) or existing_by_name[name]
            continue
        created = api.request("POST", "/v1/governance/policies", json_body=spec, token=org_token)
        pid = created.get("id", 0) if isinstance(created, dict) else 0
        policy_ids[name] = int(pid)
        print(f"    policy: {name} (id={policy_ids[name]}, mode={spec.get('mode')})")

    state.mark("governance_policies", ids=policy_ids)

    # Governance config = enforcement baseline (blocklist, default mode)
    if not state.done("governance_config"):
        api.request("PATCH", "/v1/governance/config", json_body=gov_config, token=org_token)
        state.mark("governance_config", applied=True)
        print("    governance config updated (default_mode, blocklist)")


def step_github_app_link(api: ApiClient, org_token: str, state: ProvisionState, env: dict) -> None:
    installation_id = (env.get("GITHUB_INSTALLATION_ID") or "").strip()
    if not installation_id or state.done("github_app_linked"):
        return
    api.request(
        "POST",
        "/v1/plugins/github/connect",
        json_body={"config": {"installation_id": int(installation_id)}},
        token=org_token,
    )
    state.mark("github_app_linked", installation_id=installation_id)


def step_slack(
    api: ApiClient,
    org_token: str,
    state: ProvisionState,
    env: dict,
    *,
    dry_run: bool = False,
) -> None:
    """Connect CognitivTrust Slack for the demo org and configure notifications.

    Fully automated when ``SLACK_BOT_TOKEN`` is set (from the demo workspace app
    installed via ``templates/slack-app-manifest.json``). The platform resolves
    channel names, auto-joins public channels (``channels:join``), and stores
    the notification channel ID.
    """
    bot_token = (env.get("SLACK_BOT_TOKEN") or "").strip()
    channel_target = _resolve_slack_notification_target(env)
    org_id_raw = state.steps.get("platform_org", {}).get("org_id")
    org_id = int(org_id_raw) if org_id_raw is not None else None

    if not bot_token:
        state.manual_steps.append(
            {
                "id": "slack_oauth",
                "title": "Connect Slack workspace (manual)",
                "reason": (
                    "Slack workspace installation requires OAuth consent unless "
                    "SLACK_BOT_TOKEN is provided."
                ),
                "instructions": _slack_manual_instructions(env, org_id, api, org_token),
            }
        )
        return

    connection = _slack_connection_status(api, org_token)
    already_connected = bool(connection.get("connected"))

    workspace_label = connection.get("integration_identifier") or ""

    if not already_connected and not state.done("slack_connect"):
        if not dry_run:
            auth = slack_api(bot_token, "POST", "auth.test", dry_run=dry_run)
            if not auth.get("ok"):
                raise ApiError(
                    f"SLACK_BOT_TOKEN invalid: {auth.get('error', 'auth.test failed')}"
                )
            workspace_label = auth.get("team") or auth.get("team_id") or workspace_label
            print(f"    Slack workspace: {workspace_label}")

        api.request(
            "POST",
            "/v1/plugins/slack/connect",
            json_body={"config": {"bot_token": bot_token}},
            token=org_token,
        )
        state.mark("slack_connect", workspace=workspace_label or None)
        print("    Slack connected via bot token")
    elif already_connected:
        print("    Slack already connected — skipping connect")

    if state.done("slack_channel") and not channel_target:
        return

    if channel_target and not state.done("slack_channel"):
        # PATCH chat-config resolves names → IDs and auto-joins public channels.
        api.request(
            "PATCH",
            "/v1/plugins/slack/chat-config",
            json_body={"notification_channel": channel_target},
            token=org_token,
        )
        cfg = api.request("GET", "/v1/plugins/slack/chat-config", token=org_token)
        resolved = (cfg.get("config") or {}).get("notification_channel") or channel_target
        state.mark("slack_channel", channel=resolved, requested=channel_target)
        print(f"    notification channel: {resolved}")

    send_welcome = env.get("SLACK_SEND_WELCOME", "true").lower() in ("1", "true", "yes")
    if send_welcome and channel_target and not state.done("slack_welcome"):
        welcome = (
            env.get("SLACK_WELCOME_MESSAGE")
            or ":white_check_mark: CognitivTrust demo workspace connected. "
            "Governance and security notifications will appear in this channel."
        ).strip()
        api.request(
            "POST",
            "/v1/plugins/slack/send-notification",
            json_body={"text": welcome},
            token=org_token,
        )
        state.mark("slack_welcome", sent=True)
        print("    welcome notification sent")


def mint_org_token(api: ApiClient, email: str, password: str, org_slug: str | None) -> str:
    body: dict[str, str] = {"email": email, "password": password}
    if org_slug:
        body["org_slug"] = org_slug
    resp = api.request("POST", "/v1/auth/login", json_body=body)
    token = resp.get("token")
    if not token:
        raise ApiError("Could not mint org-scoped JWT for governance/plugin setup")
    return token


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def build_summary(state: ProvisionState, env: dict, frontend_url: str) -> str:
    lines = [
        "",
        "=" * 72,
        "DEMO ACCOUNT PROVISIONING SUMMARY",
        "=" * 72,
        f"Email:     {state.email}",
    ]
    if state.steps.get("platform_org"):
        po = state.steps["platform_org"]
        lines.append(f"Platform:  org_id={po.get('org_id')} slug={po.get('slug')}")
    if state.steps.get("platform_user", {}).get("password"):
        lines.append(f"Password:  {state.steps['platform_user']['password']}  (share securely with demo user)")
    if state.steps.get("github", {}).get("org_login"):
        lines.append(f"GitHub:    https://github.com/{state.steps['github']['org_login']}")
    if state.steps.get("github_forks"):
        lines.append(f"Repos:     {', '.join(state.steps['github_forks'].get('repos', []))}")
    if state.steps.get("github_app_install_url"):
        lines.append(f"GH App:    {state.steps['github_app_install_url']}")
    if state.steps.get("slack_connect"):
        sc = state.steps["slack_connect"]
        ws = sc.get("workspace")
        if ws:
            lines.append(f"Slack:     connected ({ws})")
        else:
            lines.append("Slack:     connected")
    if state.steps.get("slack_channel"):
        ch = state.steps["slack_channel"].get("channel")
        if ch:
            lines.append(f"Slack ch:  {ch}")
    if frontend_url:
        lines.append(f"Login:     {frontend_url}")
    if state.manual_steps:
        lines.append("")
        lines.append("Manual steps remaining:")
        for i, m in enumerate(state.manual_steps, 1):
            lines.append(f"  {i}. {m['title']}")
            lines.append(f"     {m.get('reason', '')}")
    if state.errors:
        lines.append("")
        lines.append("Errors:")
        for e in state.errors:
            lines.append(f"  - {e}")
    lines.append("=" * 72)
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision demo account (internal)")
    parser.add_argument("--email", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--insecure", action="store_true", help="Skip TLS verification")
    parser.add_argument("--state-file", required=True)
    parser.add_argument("--policies", type=Path, default=DEFAULT_POLICIES)
    parser.add_argument("--governance-config", type=Path, default=DEFAULT_GOV_CONFIG)
    parser.add_argument("--step", choices=["all", "platform", "github", "governance", "slack"], default="all")
    args = parser.parse_args()

    env = dict(os.environ)
    api_url = env.get("PLATFORM_API_URL", "").strip().rstrip("/")
    if not api_url:
        print("error: PLATFORM_API_URL is required", file=sys.stderr)
        return 1

    state_path = Path(args.state_file).expanduser()
    state = ProvisionState.load(state_path, args.email)
    state.errors = []
    state.save_path = state_path  # type: ignore[attr-defined]

    api = ApiClient(api_url, dry_run=args.dry_run, insecure=args.insecure)
    frontend = env.get("FRONTEND_URL", api_url.replace("/api", "/app")).rstrip("/")

    total_steps = 5
    failed_step: str | None = None

    try:
        print(f"[1/{total_steps}] Platform: authenticating admin…")
        if args.dry_run and not (
            (env.get("PLATFORM_ADMIN_JWT") or "").strip()
            or (
                (env.get("PLATFORM_ADMIN_EMAIL") or "").strip()
                and (env.get("PLATFORM_ADMIN_PASSWORD") or "").strip()
            )
        ):
            admin_token = "dry-run-token"
            print("    [dry-run] skipping admin auth (no credentials in env)")
        else:
            admin_token = step_platform_admin_token(api, env)

        print(f"[2/{total_steps}] Platform: user & organization…")
        if args.dry_run and admin_token == "dry-run-token":
            user_id, org_id, demo_password = 0, 0, "dry-run-password"
            state.mark("platform_user", user_id=0, created=True, password=demo_password)
            state.mark(
                "platform_org",
                org_id=0,
                slug=re.sub(r"[^a-z0-9-]", "", demo_github_org_name(args.email)),
                name=f"Demo — {args.email.split('@')[0]}",
            )
        else:
            user_id, org_id, demo_password = step_platform_user_and_org(
                api, admin_token, args.email, state, env
            )
        org_slug = state.steps["platform_org"]["slug"]
        print(f"    user_id={user_id} org_id={org_id} slug={org_slug}")
        if demo_password and not args.dry_run:
            print("    demo user password generated (see summary — share securely)")

        org_token = admin_token
        pwd_for_token = (demo_password or env.get("DEMO_USER_PASSWORD", "")).strip()
        if args.dry_run:
            org_token = admin_token
        elif pwd_for_token:
            org_token = mint_org_token(api, args.email, pwd_for_token, org_slug)
        else:
            print(
                "    warning: no demo user password — governance/plugin API calls may fail "
                "without org-scoped JWT"
            )

        if args.step in ("all", "github"):
            print(f"[3/{total_steps}] GitHub: org, invite, forks…")
            gh_token = env.get("GITHUB_TOKEN", "").strip()
            if not gh_token:
                state.manual_steps.append(
                    {
                        "id": "github_token",
                        "title": "Configure GITHUB_TOKEN",
                        "reason": "No GitHub token provided.",
                        "instructions": "Export GITHUB_TOKEN with admin:org and repo scopes, then re-run.",
                    }
                )
                print("    skipped (GITHUB_TOKEN not set)")
            else:
                step_github(gh_token, args.email, state, env, args.dry_run)
                if env.get("GITHUB_INSTALLATION_ID"):
                    step_github_app_link(api, org_token, state, env)

        if args.step in ("all", "governance"):
            print(f"[4/{total_steps}] Governance: policies & enforcement config…")
            step_governance(api, org_token, state, args.policies, args.governance_config)

        if args.step in ("all", "slack"):
            print(f"[5/{total_steps}] Slack: integration…")
            step_slack(api, org_token, state, env, dry_run=args.dry_run)

    except ApiError as exc:
        failed_step = str(exc)
        state.errors.append(str(exc))
        print(f"\nFAILED: {exc}", file=sys.stderr)
        if exc.body:
            print(exc.body[:500], file=sys.stderr)
    finally:
        if not args.dry_run or state.errors:
            state.save(state_path)

    print(build_summary(state, env, frontend))

    if failed_step:
        print("\nResume after fixing the issue:")
        print(f"  ./scripts/setup-demo-account.sh --email {args.email} --resume")
        print(f"\nState file: {state_path}")
        return 1

    if state.manual_steps and args.step == "all" and not failed_step:
        return 2  # partial success — automated steps OK, manual follow-ups listed
    return 0


if __name__ == "__main__":
    sys.exit(main())
