---
title: Plugin System
tags: [plugin, base-plugin, vcs, ide, chat, ticket, webhook, credential, auto-discovery, integration, architecture]
---

# Plugin System

The Plugin System is the extensibility framework that connects CognitivTrust to external services. Every integration (GitHub, Slack, Jira, Cursor, Azure DevOps) is a plugin. Plugins are auto-discovered at startup, self-register their capabilities, and expose a unified API surface at `/v1/plugins/`.

**Why it exists**: External integrations differ wildly — OAuth flows, webhook signatures, API shapes, credential lifecycles. The plugin system provides a consistent abstraction so that new integrations can be added without modifying routers or business logic, category-specific endpoints are automatically exposed, and credential management follows a consistent pattern.

## Plugin Categories

| Category | Base Class | Capabilities | Examples |
|----------|------------|-------------|---------|
| **Version Control** | `BaseVCSPlugin` | Repos, branches, PRs, webhooks | GitHub, Azure DevOps |
| **IDE** | `BaseIDEPlugin` | Setup, session, token refresh, hooks | Cursor, Claude Code |
| **Chat** | `BaseChatPlugin` | Messaging, notifications, channels | Slack |
| **Ticket Orchestration** | `BaseTicketPlugin` | Ticket CRUD, projects | Jira |
| **Deployment** | `BaseDeploymentPlugin` | Triggers, status | *(coming soon)* |

## Auto-Discovery

Plugins are discovered automatically at startup. As long as a plugin file is at `plugins/<category>/<provider>/plugin.py` and exports `plugin = YourPlugin()`, it is registered. No manual registration is required.

---

## Plugin File Structure

```
backend/plugins/
  base.py                              # BasePlugin ABC
  categories.py                        # PluginCapability, PluginCategory, CredentialType enums
  registry.py                          # PluginRegistry with auto-discovery
  manifest_schema.json                 # JSON Schema for manifest.json
  manifest_validator.py                # Pydantic models + load_and_validate()
  version_control/
    base_vcs.py                        # BaseVCSPlugin
    github/
      plugin.py                        # GitHubPlugin
      manifest.json                    # UI manifest
    azure_devops/
      plugin.py                        # AzureDevOpsPlugin
      manifest.json                    # UI manifest
  ide/
    base_ide.py                        # BaseIDEPlugin
    cursor/
      plugin.py                        # CursorPlugin
      manifest.json                    # UI manifest
    claude_code/
      plugin.py                        # ClaudeCodePlugin
      manifest.json                    # UI manifest
  chat/
    base_chat.py                       # BaseChatPlugin
    slack/
      plugin.py                        # SlackPlugin
      manifest.json                    # UI manifest
  ticket_orchestration/
    base_ticket.py                     # BaseTicketPlugin
    jira/
      plugin.py                        # JiraPlugin
      manifest.json                    # UI manifest
  deployment/
    base_deployment.py                 # BaseDeploymentPlugin
```

---

## Plugin Manifest (`manifest.json`)

Every plugin declares its UI metadata in a `manifest.json` file alongside `plugin.py`. The manifest drives the frontend dynamically — no frontend code changes are needed when adding a new plugin.

### Required Fields

| Field | Type | Description |
|-------|------|-------------|
| `plugin_id` | string | Unique ID, must match `plugin_id` in `plugin.py`. Pattern: `^[a-z][a-z0-9_]{1,49}$` |
| `display_name` | string | Human-readable name shown in the UI |
| `category` | string | One of: `platform`, `version_control`, `ide`, `chat`, `ticket_orchestration`, `knowledge_base`, `deployment` |
| `capabilities` | string[] | Declared capabilities (e.g. `oauth`, `webhooks`, `fetch_repos`) |
| `credential_type` | string | One of: `oauth`, `pat`, `bot_token`, `app_key`, `api_key` |
| `connect_flow` | object | Describes how the user connects this plugin |

### Optional Fields

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `description` | string | `null` | Short description shown on plugin cards |
| `icon_url` | string | `null` | Path to icon (must start with `/static/` or `http(s)://`) |
| `color` | string | `null` | Brand color as 6-digit hex (e.g. `#0052CC`) |
| `icon_needs_light_bg` | boolean | `false` | Wrap icon in a light tile on dark UI |
| `order` | integer | `100` | Sort order within category (lower = first) |
| `status` | string | `"available"` | `available`, `coming_soon`, `beta`, or `internal` (see note below) |
| `status_label` | string | `null` | Custom badge text |
| `admin_required` | boolean | `false` | Enables RBAC on the connect flow — only org admins can initiate the connection. Non-admins see the connect button disabled. Also shows an admin badge on the plugin card. |
| `admin_note` | string | `null` | Tooltip for admin badge |
| `supports_refresh` | boolean | `false` | Whether credential supports refresh |
| `scopes_display` | array | `[]` | Permissions to show on setup page |
| `setup_sections` | array | `[]` | Sections to render on the manage page |

> **`internal` status**: Plugins with `status: "internal"` are **completely hidden from the frontend** — they are filtered out of `GET /v1/plugins` at the API layer. Use this for implementation-isolation plugins managed by a parent shared plugin (e.g. `atlassian_forge_jira` is internal and managed by `atlassian_forge`). Internal plugins must set `connect_flow: { "type": "none" }`. See the [Atlassian architecture doc](../integrations/atlassian-forge/architecture.md) for an example.

### Connect Flow Types

| Type | Description |
|------|-------------|
| `oauth` | Redirect-based OAuth flow. Supports `admin_required` for org-admin-only initiation and `admin_warning` for a consent-page callout reminding the user that a third-party workspace admin may be required. |
| `app_install` | App installation (e.g. GitHub App) |
| `form` | Form with fields (e.g. PAT + instance URL) |
| `deployment_picker` | Choose between deployments (e.g. Jira Cloud vs Data Center) |
| `none` | No connect flow (e.g. IDE plugins) |

> **`admin_required` + `oauth` pattern**: For integrations that require an org admin to initiate and a third-party workspace admin to approve (such as Linear), set `admin_required: true` and use `connect_flow.type: "oauth"`. This combination locks the connect button for non-admins via RBAC and surfaces the `admin_warning` callout on the OAuth consent step if provided.

### Setup Section Types

| Type | Description |
|------|-------------|
| `scopes` | Display permissions/scopes |
| `app_installations` | Manage linked App installations |
| `repositories` | List repositories |
| `chat_config` | Notification channel config |
| `checklist` | Integration diagnostic checklist |
| `setup_guide` | Step-by-step setup guide with optional CLI command |

### Minimal Example

```json
{
  "plugin_id": "bitbucket",
  "display_name": "Bitbucket",
  "description": "Bitbucket Cloud integration for repositories and pull requests",
  "category": "version_control",
  "icon_url": "/static/plugin-icons/bitbucket.svg",
  "color": "#0052CC",
  "order": 30,
  "status": "available",
  "capabilities": ["oauth", "webhooks", "fetch_repos", "fetch_branches"],
  "credential_type": "oauth",
  "supports_refresh": true,
  "connect_flow": {
    "type": "oauth",
    "button_label": "Connect Bitbucket",
    "button_icon": "external_link"
  },
  "scopes_display": [
    { "scope": "repository", "description": "Read access to repositories" },
    { "scope": "pullrequest", "description": "Read/write pull requests" }
  ],
  "setup_sections": [
    { "type": "scopes" },
    { "type": "repositories" }
  ]
}
```

### Validation

Manifests are validated at startup by `PluginRegistry.discover_and_register()`. Invalid manifests cause the plugin to be skipped (not crash the application). Validation uses Pydantic v2 models in `plugins/manifest_validator.py`.

The JSON Schema at `plugins/manifest_schema.json` can be used for IDE autocompletion by adding `"$schema": "../manifest_schema.json"` to your manifest.

---

## Creating a New Plugin

### Step 1: Choose a Base Class

| Base Class | Category | When to Use |
|------------|----------|-------------|
| `BaseVCSPlugin` | `VERSION_CONTROL` | Git hosting providers |
| `BaseIDEPlugin` | `IDE` | Code editors and AI coding tools |
| `BaseChatPlugin` | `CHAT` | Messaging platforms |
| `BaseTicketPlugin` | `TICKET_ORCHESTRATION` | Issue trackers |
| `BaseDeploymentPlugin` | `DEPLOYMENT` | CI/CD and deployment pipelines |

### Step 2: Create the Plugin Directory

```
plugins/<category>/<provider>/
  __init__.py     # re-export: from .plugin import plugin
  plugin.py       # plugin class + module-level instance
  manifest.json   # UI manifest (see Plugin Manifest section above)
```

### Step 3: Implement the Plugin

#### VCS Plugin Example

```python
from plugins.base import CredentialPolicy
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.version_control.base_vcs import BaseVCSPlugin

class BitbucketPlugin(BaseVCSPlugin):
    plugin_id = "bitbucket"
    display_name = "Bitbucket"
    category = PluginCategory.VERSION_CONTROL
    capabilities = {
        PluginCapability.OAUTH,
        PluginCapability.FETCH_REPOS,
        PluginCapability.FETCH_BRANCHES,
        PluginCapability.WEBHOOKS,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.OAUTH,
        supports_refresh=True,
        ttl_seconds=3600,
    )

    async def connect(self, org_id, config, *, user=None):
        return {"status": "connected", "plugin_id": self.plugin_id}

    async def disconnect(self, org_id):
        self.persist_disconnection(org_id)

    async def health_check(self, org_id):
        return {"healthy": True}

    async def list_repositories(self, token, query_params):
        # Call Bitbucket API
        ...

    async def list_branches(self, token, repository):
        ...

    def normalize_repo(self, provider_repo):
        ...

    def get_clone_url(self, repo):
        ...

    def build_git_auth_env(self, token):
        ...

plugin = BitbucketPlugin()
```

#### Chat Plugin Example

```python
from plugins.chat.base_chat import BaseChatPlugin

class TeamsPlugin(BaseChatPlugin):
    plugin_id = "teams"
    display_name = "Microsoft Teams"
    category = PluginCategory.CHAT
    capabilities = {
        PluginCapability.WEBHOOKS,
        PluginCapability.SEND_NOTIFICATIONS,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.BOT_TOKEN,
    )

    async def connect(self, org_id, config, *, user=None):
        return self.persist_connection(
            org_id,
            access_token=config.get("bot_token"),
            integration_identifier=config.get("team_name", ""),
            config={"notification_channel": config.get("notification_channel", "")},
            connected_by=user["id"] if user else None,
        )

    async def disconnect(self, org_id):
        self.persist_disconnection(org_id)

    async def health_check(self, org_id):
        token = self.get_stored_token(org_id)
        return {"healthy": bool(token)}

    async def send_message(self, org_id, channel, text, **kwargs):
        ...

    async def send_notification(self, org_id, text, *, channel=None, **kwargs):
        if not channel:
            channel = self._get_notification_channel(org_id)
        return await self.send_message(org_id, channel, text)

    async def list_channels(self, org_id, **kwargs):
        ...

plugin = TeamsPlugin()
```

> **Single-integration limit**: Chat and Ticket categories enforce one active integration per org. The `connect` endpoint checks this before allowing a connection.

### Step 4: Create the Manifest

Create a `manifest.json` in the same directory as `plugin.py`. See the **Plugin Manifest** section above for the full schema. The `plugin_id` in the manifest **must match** the `plugin_id` class attribute in `plugin.py`.

### Step 5: Auto-Discovery

Auto-discovery runs at startup via `PluginRegistry.discover_and_register()`. As long as:
- File path is `plugins/<category>/<provider>/plugin.py`
- Module exports `plugin = YourPlugin()` at module level
- `__init__.py` exists
- A valid `manifest.json` exists alongside `plugin.py`

...the plugin is registered automatically. No router or frontend changes needed. Plugins with missing or invalid manifests are logged and skipped.

### Step 6: Testing

```python
# backend/tests/plugins/test_bitbucket_plugin.py
from plugins.version_control.bitbucket.plugin import BitbucketPlugin, plugin
from plugins.categories import PluginCapability
from plugins.manifest_validator import load_and_validate
from pathlib import Path

def test_meta():
    assert plugin.plugin_id == "bitbucket"
    assert plugin.supports(PluginCapability.FETCH_REPOS)
    assert plugin.category.value == "version_control"

def test_manifest_valid():
    manifest_path = Path(__file__).resolve().parents[2] / "plugins/version_control/bitbucket/manifest.json"
    manifest = load_and_validate(manifest_path)
    assert manifest.plugin_id == "bitbucket"
    assert manifest.category == "version_control"

def test_discovery():
    from plugins.registry import PluginRegistry
    registry = PluginRegistry()
    registry.discover_and_register()
    assert "bitbucket" in registry.list_plugin_ids()
```

---

## Handling Webhooks

Plugins that declare `PluginCapability.WEBHOOKS` must implement `handle_webhook(self, org_id, payload)` and return a `UnifiedEventContract`.

### The Unified Event Contract

All events must be normalized to `core.events.contract.UnifiedEventContract` before being processed. This is how the AI agent and downstream tasks consume events — regardless of which provider sent them.

```python
from core.events.contract import UnifiedEventContract
from datetime import datetime, timezone

async def handle_webhook(self, org_id: int, payload: dict) -> UnifiedEventContract:
    action = payload.get("action")

    if payload.get("pull_request") and action == "opened":
        event_type = "pull_request.opened"
        category = "pull_request"
    elif payload.get("push"):
        event_type = "push"
        category = "push"
    else:
        event_type = "unknown"
        category = "unknown"

    return UnifiedEventContract(
        category=category,
        event_type=event_type,
        source=self.plugin_id,
        external_id=str(payload.get("pull_request", {}).get("number", "")),
        timestamp=datetime.now(timezone.utc),
        metadata={
            "title": payload.get("pull_request", {}).get("title"),
            "source_branch": payload.get("pull_request", {}).get("head", {}).get("ref"),
        },
        raw_payload=payload,
    )
```

Webhooks are ingested at `POST /v1/plugins/{plugin_id}/webhooks?org_id={org_id}`, persisted to `webhook_events`, then dispatched to a Celery task for async processing.

---

## Credential Lifecycle

Each plugin declares a `CredentialPolicy`:

| Field | Description |
|-------|-------------|
| `credential_type` | `OAUTH`, `PAT`, `BOT_TOKEN`, `API_KEY`, `APP_PRIVATE_KEY` |
| `supports_refresh` | Whether credentials can be auto-refreshed |
| `ttl_seconds` | Known expiry time (`None` = doesn't expire) |
| `validate_interval` | How often to validate non-expiring credentials |
| `refresh_threshold_pct` | Refresh when TTL is this % remaining |

Override these methods for custom credential behavior:

| Method | Description |
|--------|-------------|
| `refresh_credential(org_id)` | Refresh the credential (e.g. exchange refresh token) |
| `validate_credential(org_id)` | Check that the stored credential is still valid |
| `on_credential_expired(org_id)` | Called when a credential expires without refresh |

Celery Beat runs `maintain_plugin_credentials` every 5 minutes to proactively refresh all connected plugins.

---

## Capabilities Reference

| Capability | Description | Endpoints Enabled |
|------------|-------------|-------------------|
| `OAUTH` | Plugin uses OAuth flow | OAuth connect/callback routes |
| `APP_INSTALL` | Plugin uses App-based installation (not user OAuth) | App install redirect + setup callback |
| `WEBHOOKS` | Receives inbound webhooks | `POST /webhooks` |
| `FETCH_REPOS` | Can list repositories | `GET /repos` |
| `FETCH_BRANCHES` | Can list branches | `GET /branches` |
| `CLONE_REPO` | Can generate clone URLs (deprecated — prefer VCS Content API below) | `GET /clone-url` |
| `FETCH_FILE_CONTENT` | Retrieve a single file's content via VCS API | Used by `VCSContentService` |
| `FETCH_REPO_TREE` | Retrieve the full recursive file tree for a ref | Used by `VCSContentService` |
| `FETCH_FILES_BATCH` | Retrieve multiple files concurrently | Used by `VCSContentService` |
| `SEND_NOTIFICATIONS` | Can send messages | `POST /send-notification` |
| `CREATE_TICKETS` | Can create issue tickets | `POST /tickets` |
| `SEND_INSTRUCTIONS` | Can receive instructions (IDE) | Setup/hooks endpoints |
| `RECEIVE_EVENTS` | Can receive events (IDE) | Session + heartbeat |

### VCS Content API (Zero-Clone)

VCS plugins implement three methods to support on-the-fly code access by `VCSContentService`. `BaseVCSPlugin` provides default implementations — override them in your plugin and declare the corresponding capabilities in `manifest.json`:

| Method | Signature | Description |
|---|---|---|
| `get_repository_tree` | `(token, owner, repo, *, ref)` → `List[Dict]` | Full recursive file tree. Each entry needs `path`, `type` (`"blob"` / `"tree"`), `size`. |
| `get_file_content` | `(token, owner, repo, path, *, ref)` → `Dict` | Returns `{"content": str}` for a single file. |
| `get_files_batch` | `(token, owner, repo, paths, *, ref)` → `Dict[str, str]` | Returns `{path: content}` map; fetch concurrently where possible. |
| `resolve_ref_sha` | `(token, owner, repo, ref)` → `str` | Resolve branch/tag to full commit SHA. |

These are called internally by `VCSContentService` and never surfaced as HTTP routes. Add `fetch_file_content`, `fetch_repo_tree`, and `fetch_files_batch` to your `manifest.json` `capabilities` array when you implement them.

See [Zero-Clone VCS Gateway](../project-analysis/zero-clone-vcs-gateway.md) for architectural context.

---

## What Each Base Class Provides for Free

| Base Class | Auto-provided endpoints |
|------------|-------------------------|
| `BaseIDEPlugin` | `setup/complete`, `setup/poll`, `token/refresh`, `heartbeat`, `session/end`, `sessions`, `hooks` |
| `BaseVCSPlugin` | `repos`, `branches`, `pulls`, `organizations`, `projects`, `webhooks/config` |
| `BaseChatPlugin` | `channels`, `send-message`, `send-notification`, `chat-config` |
| `BaseTicketPlugin` | `projects` |
| All plugins | `checklist` (integration diagnostic) |

---

## Plugin Testing Environment Variables

Each plugin reads its own set of environment variables for credentials, webhook secrets, and dev-mode overrides. These are separate from the central `Settings` dataclass — they are `os.getenv()` calls inside the plugin files themselves.

### Shared — Webhook URL Override (VCS plugins)

Both `GitHubPlugin` and `AzureDevOpsPlugin` use this fallback chain when auto-registering webhooks:

```
DEV_WEBHOOK_URL  →  API_BASE_URL  →  API_BASE  →  http://localhost/api
```

Set `DEV_WEBHOOK_URL` to your ngrok URL during local development so webhooks reach your machine without changing the OAuth redirect URI registered with the provider.

### Per-Plugin Variable Summary

| Plugin | Variable | Purpose | Production? |
|--------|----------|---------|-------------|
| **GitHub** | `GH_CLIENT_ID` / `GH_CLIENT_SECRET` | OAuth App for platform *login* only | Yes |
| | `GH_APP_ID` | GitHub App numeric ID | Yes |
| | `GH_APP_PRIVATE_KEY` | Base64-encoded PEM private key | Yes |
| | `GH_APP_WEBHOOK_SECRET` | Webhook HMAC secret — required | Yes |
| | `GH_APP_SLUG` | App slug for install URL construction | Yes |
| **Azure DevOps** | `AZURE_DEVOPS_CLIENT_ID` (`ADO_CLIENT_ID`, `AZDO_CLIENT_ID`) | OAuth App ID (all three are equivalent) | Yes |
| | `AZURE_DEVOPS_CLIENT_SECRET` (`ADO_CLIENT_SECRET`, `AZDO_CLIENT_SECRET`) | OAuth client secret | Yes |
| | `AZURE_DEVOPS_TENANT_ID` | AAD tenant scope. Default: `organizations` | Yes |
| | `AZURE_DEVOPS_REDIRECT_URI` (`AZURE_REDIRECT_URI`) | Override OAuth redirect URI | Optional |
| | `ADO_WEBHOOK_SECRET` | Service hook HMAC secret. Defaults to `ct_ado_wh_<org_id>` | Recommended |
| | `DEV_WEBHOOK_URL` | Override webhook registration URL (ngrok) | Dev only |
| **Slack** | `SLACK_CLIENT_ID` / `SLACK_CLIENT_SECRET` | OAuth App credentials | Yes |
| | `SLACK_SIGNING_SECRET` | Webhook signature verification. Webhooks rejected if unset. | Yes |
| | `SLACK_BOT_SCOPES` | Comma-separated OAuth scopes override | Optional |
| | `SLACK_DEV_MODE` | `true` to bypass OAuth DB lookup | Dev only |
| | `SLACK_BOT_TOKEN` | Static bot token (`xoxb-...`) used when dev mode active | Dev only |
| | `SLACK_DEV_ORG_ID` | Org ID to use when webhook has no matching `team_id` | Dev only |
| | `SLACK_DEV_CHANNEL` | Fallback notification channel in dev mode | Dev only |
| **Jira** | _(none)_ | Credentials stored in DB only | — |
| **Cursor / Claude Code** | _(none)_ | API keys stored in DB via `CredentialType.API_KEY` | — |

> For full descriptions, example `.env` snippets, and ngrok setup steps, see [Environment Variables — Plugin Dev & Testing](../../development/environment-variables.md#plugin-dev--testing-variables).

---

## See Also

- [Plugin System Overview](overview.md)
- [Plugin API](api.md)
- [Plugin Troubleshooting](troubleshooting.md)
- [Environment Variables Reference — Plugin Dev & Testing](../../development/environment-variables.md#plugin-dev--testing-variables)
- [IDE Integration — BaseIDEPlugin detail](../ide-integration/developer-guide.md)
- [Background Tasks — webhook processing](../background-tasks/developer-guide.md)
