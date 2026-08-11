# Cursor Slack App & GitHub App — Complete Feature & UX Reference

> **Purpose:** This document is a comprehensive reference of all features, workflows, and user experience flows supported by the official Cursor Slack App and Cursor GitHub App (as of May 2026). Use it to plan backend, integration, and product changes to our own Slack and GitHub apps.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Cursor Slack App](#2-cursor-slack-app)
   - [Installation & Setup](#21-installation--setup)
   - [Core Invocation Model](#22-core-invocation-model)
   - [Commands & Syntax](#23-commands--syntax)
   - [Options & Parameters](#24-options--parameters)
   - [Thread Context & Conversation Awareness](#25-thread-context--conversation-awareness)
   - [Repository Routing & Selection](#26-repository-routing--selection)
   - [Agent Lifecycle & Status Feedback](#27-agent-lifecycle--status-feedback)
   - [Agent Management](#28-agent-management)
   - [Channel-Level Settings](#29-channel-level-settings)
   - [Personal & Team-Level Defaults](#210-personal--team-level-defaults)
   - [Routing Rules](#211-routing-rules)
   - [Privacy Controls](#212-privacy-controls)
   - [Slack Permissions Requested](#213-slack-permissions-requested)
   - [Slack Automations (Event-Driven)](#214-slack-automations-event-driven)
   - [UX Flow: End-to-End Slack Agent Run](#215-ux-flow-end-to-end-slack-agent-run)
3. [Cursor GitHub App](#3-cursor-github-app)
   - [Installation & Setup](#31-installation--setup)
   - [GitHub Enterprise Server Support](#32-github-enterprise-server-support)
   - [GitHub App Permissions](#33-github-app-permissions)
   - [Cloud Agent Trigger via GitHub Comment](#34-cloud-agent-trigger-via-github-comment)
   - [Bugbot — Automated PR Review](#35-bugbot--automated-pr-review)
   - [Bugbot Configuration Hierarchy](#36-bugbot-configuration-hierarchy)
   - [Bugbot Rules System](#37-bugbot-rules-system)
   - [Bugbot Autofix](#38-bugbot-autofix)
   - [Bugbot CI Check Statuses](#39-bugbot-ci-check-statuses)
   - [Bugbot Analytics](#310-bugbot-analytics)
   - [Bugbot Admin API](#311-bugbot-admin-api)
   - [GitHub Actions / CI Integration](#312-github-actions--ci-integration)
   - [Automatic CI Failure Fixing](#313-automatic-ci-failure-fixing)
   - [PR Review Experience (Cursor 3.x)](#314-pr-review-experience-cursor-3x)
   - [IP Allow List & Networking](#315-ip-allow-list--networking)
   - [UX Flow: End-to-End GitHub PR Lifecycle](#316-ux-flow-end-to-end-github-pr-lifecycle)
4. [Cloud Agents — Shared Foundation](#4-cloud-agents--shared-foundation)
   - [What is a Cloud Agent?](#41-what-is-a-cloud-agent)
   - [Environment Setup](#42-environment-setup)
   - [Models & Max Mode](#43-models--max-mode)
   - [MCP Support](#44-mcp-support)
   - [Hooks Support](#45-hooks-support)
   - [Artifacts & Remote Desktop](#46-artifacts--remote-desktop)
   - [Secrets Management](#47-secrets-management)
   - [Security & Privacy](#48-security--privacy)
   - [Data Retention](#49-data-retention)
   - [Network Access Controls](#410-network-access-controls)
5. [Cloud Agents REST API](#5-cloud-agents-rest-api)
   - [v0 API Endpoints](#51-v0-api-endpoints)
   - [Webhooks](#52-webhooks)
6. [Automations System](#6-automations-system)
   - [Trigger Types](#61-trigger-types)
   - [Tools Available to Automations](#62-tools-available-to-automations)
   - [Automation Settings](#63-automation-settings)
   - [Permission Scopes & Identity](#64-permission-scopes--identity)
7. [Billing Model](#7-billing-model)
8. [Key Differences from Typical Integrations](#8-key-differences-from-typical-integrations)
9. [Planning Notes — What to Consider When Building Our Own](#9-planning-notes--what-to-consider-when-building-our-own)

---

## 1. Overview

Cursor exposes two first-party app integrations that allow users to interact with AI coding agents without opening the IDE:

| App | Primary Entry Point | Core Capability |
|-----|-------------------|-----------------|
| **Cursor Slack App** | Mention `@Cursor` in any channel or DM | Launch Cloud Agents from Slack; receive status updates and PR links in the thread |
| **Cursor GitHub App** | Install via GitHub Marketplace + dashboard; comment `@cursor` on PR/issue | PR review (Bugbot), automated CI fixes, agent-triggered code changes |

Both apps are built on top of **Cloud Agents** — isolated VMs in Cursor's AWS infrastructure that clone repos, run code, and open pull requests. Understanding the shared Cloud Agent foundation is as important as understanding each integration's surface layer.

---

## 2. Cursor Slack App

### 2.1 Installation & Setup

**Installation Steps:**
1. Go to `cursor.com/dashboard/integrations`
2. Click **Connect** next to Slack (or go directly to `cursor.com/api/install-slack-app`)
3. Grant OAuth permissions in the Slack workspace installer
4. Redirected back to Cursor to finalize:
   - Connect GitHub (if not already connected)
   - Pick a default repository
   - Enable usage-based pricing
   - Confirm privacy settings

**Requirements:**
- Cursor workspace admin access
- Slack workspace admin access (to install the app)
- A paid Cursor plan (usage-based pricing enabled)
- GitHub (or GitLab) connection for repository access

### 2.2 Core Invocation Model

- Mention `@Cursor` with a natural-language prompt in any Slack channel, thread, or DM
- Cursor automatically selects the correct repository and model based on:
  1. Message content (explicit repo names or keywords)
  2. Recent agent activity
  3. Routing rules (keyword → repo mappings)
  4. Channel default repository
  5. Personal default repository (fallback)
- The agent is launched as a **Cloud Agent** in a remote isolated VM
- The agent reads the **entire Slack thread** for context before executing
- Status updates are posted back into the same Slack thread
- On completion, a link to the created GitHub PR is posted

### 2.3 Commands & Syntax

| Command | Behavior |
|---------|----------|
| `@Cursor [prompt]` | Start a new Cloud Agent. If a thread already has an agent you own, adds follow-up instructions instead |
| `@Cursor agent [prompt]` | Force-create a new agent in a thread (even if one exists) |
| `@Cursor [options] [prompt]` | Use inline options like `branch=dev autopr=false` |
| `@Cursor list my agents` | Show all currently running agents |
| `@Cursor settings` | Open settings modal for the current channel |
| `@Cursor help` | Show up-to-date command list in Slack |

**Follow-up instructions (two methods):**
- Mention `@Cursor [follow-up]` in the same thread (only works if you own the agent)
- Use the context menu `⋯` → **Add follow-up** (precise targeting when multiple agents exist in a thread)

### 2.4 Options & Parameters

Inline options can appear anywhere in the message; Cursor parses them regardless of position.

| Option | Description | Example |
|--------|-------------|---------|
| `branch` | Specify the base branch for the agent | `branch=main`, `branch=dev` |
| `autopr` | Enable or disable automatic PR creation on completion | `autopr=false`, `autopr=true` |
| Model selection | Mention model name naturally or with `with` | `@Cursor with opus, fix the login bug` |
| Repo selection | Include repo name naturally in the message | `@Cursor in backend-api, fix rate limiting` |

**Syntax formats supported:**

Natural language:
```
@Cursor with opus, fix the login bug in backend-api
```

Inline key=value:
```
@Cursor branch=dev autopr=false Fix the login bug in backend-api
```

**Option precedence:**
1. Explicit inline values override defaults
2. Later values override earlier duplicates
3. Inline options take precedence over settings modal defaults

### 2.5 Thread Context & Conversation Awareness

- Cloud Agents read the **entire thread** before executing — no need to re-explain the issue
- Useful pattern: team discusses a bug in a thread → someone mentions `@Cursor` and the agent implements the agreed solution
- Follow-up messages are queued if agent is still running; they're processed after current step completes
- Agents can be directed at different repos within the same thread by specifying a repo name

**Limitations (as of 2026):**
- Only public Slack channels are visible to Slack automation triggers
- Slack Connect (external workspace) channels: display of agent summaries in external channels is configurable via privacy settings

### 2.6 Repository Routing & Selection

**Automatic routing order (evaluated in priority):**

1. **Message content** — explicit repo names or keywords in the prompt
2. **Recent agent activity** — repos you've used recently get higher weighting
3. **Routing rules** — admin-defined keyword → repo mappings
4. **Channel default** — set via `@Cursor settings` in that channel
5. **Personal default** — set in `cursor.com/dashboard/cloud-agents`

**Channel-level settings override personal defaults** for all team members in that channel. Explicit repo mentions always override everything.

### 2.7 Agent Lifecycle & Status Feedback

The Slack thread provides a real-time status feed:

| Stage | What Appears in Slack |
|-------|-----------------------|
| Agent starting | `⏳` reaction on the triggering message |
| Agent running | Option to **Open in Cursor** to watch progress live |
| Agent complete | `✅` reaction + notification + link to GitHub PR |
| Agent error / failed | `❌` reaction + error message |
| Agent cancelled | Status update in thread |

**Reaction-based status system:**
- `⏳` — running
- `✅` — completed successfully
- `❌` — failed/error

### 2.8 Agent Management

Available via the `⋯` context menu on any agent message:

| Action | Description |
|--------|-------------|
| **Add follow-up** | Send additional instructions to an existing agent |
| **Delete** | Stop and permanently archive the agent |
| **View request ID** | Get unique ID for troubleshooting (include in support tickets) |
| **Give feedback** | Rate agent performance |

`@Cursor list my agents` shows all running agents across all channels.

### 2.9 Channel-Level Settings

Run `@Cursor settings` in any public channel to configure:
- **Default repository** for that channel — overrides personal defaults for all team members
- Channel settings only apply to public channels
- Useful when different teams work on different repos and want consistent defaults

**Use case examples:**
- `#frontend-team` → default repo: `acme/web-app`
- `#backend-infra` → default repo: `acme/backend-services`
- `#mobile` → default repo: `acme/mobile-app`

### 2.10 Personal & Team-Level Defaults

Managed at `cursor.com/dashboard/cloud-agents`:

| Setting | Scope | Description |
|---------|-------|-------------|
| Default model | Personal | Used when no model specified in message |
| Default repository | Personal | Fallback when no other routing matches |
| Base branch | Personal | Starting branch for agents (blank = repo default, usually `main`) |
| Display agent summary | Personal | Show agent summaries and diff images in Slack |
| Display summary in external channels | Personal | Control Slack Connect summary visibility |

### 2.11 Routing Rules

Defined in `cursor.com/dashboard/cloud-agents` under **Routing Rules**:
- Map keywords to specific repositories
- Evaluated in order after message content and recent activity
- Example mappings:

| Keyword | Repository |
|---------|-----------|
| `frontend` | `acme/web-app` |
| `mobile` | `acme/mobile-app` |
| `api` | `acme/backend-services` |
| `docs` | `acme/documentation` |

So `@Cursor fix the frontend nav bug` auto-routes to `acme/web-app`.

### 2.12 Privacy Controls

- **Privacy Mode** supported — code not used for training
- **Display Agent Summary**: toggle showing diff images / file paths in Slack (may reveal code snippets)
- **Display Agent Summary in External Channels**: separate toggle for Slack Connect / guest channels
- **Legacy Privacy Mode NOT supported** — Cloud Agents require temporary code storage while running
- Code stored only in isolated VMs for duration of agent run; deleted after

### 2.13 Slack Permissions Requested

The Cursor Slack App requests the following OAuth scopes:

| Permission | Purpose |
|-----------|---------|
| `app_mentions:read` | Detect @mentions to start agents |
| `channels:history` | Read thread messages for follow-up context |
| `channels:join` | Auto-join public channels when invited |
| `channels:read` | Access channel metadata for posting replies |
| `chat:write` | Send status updates, completion notifications, PR links |
| `files:read` | Download shared files (logs, screenshots, code) for context |
| `files:write` | Upload visual summaries of agent changes |
| `groups:history` | Read private channel messages for context |
| `groups:read` | Access private channel metadata |
| `im:history` | Access DM history for continued conversations |
| `im:read` | Read DM metadata |
| `im:write` | Initiate DMs for private notifications |
| `mpim:history` | Access group DM history |
| `mpim:read` | Read group DM metadata |
| `reactions:read` | Observe emoji reactions for feedback signals |
| `reactions:write` | Add emoji reactions (⏳✅❌) as status indicators |
| `team:read` | Identify workspace for separating installations |
| `users:read` | Match Slack users to Cursor accounts for permissions |

### 2.14 Slack Automations (Event-Driven)

The Slack integration also supports **Automations** — background agents triggered by Slack events rather than explicit `@Cursor` mentions:

**Available Slack triggers:**
- **New message in channel** — fires when a message is sent to a public channel (add keyword/regex filter to scope to thread replies)
- **Channel created** — fires when a new public channel is created

**Common Slack-driven automation patterns:**
- Monitor a `#bugs` channel and auto-triage incoming error reports
- Watch a `#deployments` channel and auto-generate release notes
- Respond to specific keywords in any channel to kick off code changes

Automations can also **send messages back to Slack** using the **Send to Slack** tool, enabling closed-loop workflows entirely within Slack.

### 2.15 UX Flow: End-to-End Slack Agent Run

```
User mentions @Cursor in a Slack channel
        │
        ▼
Cursor bot reacts ⏳ to the message
        │
        ▼
Bot posts: "Starting agent..." + "Open in Cursor" link
        │
        ▼
Cloud Agent boots in isolated VM
  - Clones repository
  - Reads full Slack thread for context
  - Runs update/install scripts
        │
        ▼
Agent works on the task
  - Writes code
  - Runs tests (if environment configured)
  - Takes screenshots/videos as artifacts
        │
        ▼
[Optional] User sends follow-up: @Cursor [more instructions]
  ↕ (queued and applied sequentially)
        │
        ▼
Agent completes → creates PR on GitHub
        │
        ▼
Cursor bot reacts ✅ to original message
Bot posts in thread:
  - Summary of changes
  - Link to GitHub PR
  - Diff preview image (if Display Agent Summary enabled)
        │
        ▼
User clicks PR link → reviews on GitHub or "Open in Cursor"
```

---

## 3. Cursor GitHub App

### 3.1 Installation & Setup

**GitHub.com:**
1. Go to `cursor.com/dashboard/integrations`
2. Click **Connect** next to GitHub
3. Choose **All repositories** or **Selected repositories**
4. Return to dashboard to configure features per repository

**Disconnect:** Return to integrations dashboard → **Disconnect Account**

**Requirements:**
- Cursor admin access
- GitHub org admin access (for org-level installation)

### 3.2 GitHub Enterprise Server Support

Supports GHES v3.8 and later.

**Networking options:**

| Method | Description | Best For |
|--------|-------------|---------|
| **IP Whitelisting** | Add 3 Cursor IPs to GitHub allowlist | Simple setups |
| **PrivateLink (AWS)** | Private network connection (Enterprise only) | Private network instances behind AWS firewall |
| **Private Service Connect (GCP)** | Private network (Enterprise only) | GCP environments |
| **Reverse Proxy Tunnel** | On-prem tunnel with long-lived websocket to Cursor (Enterprise only) | Environments with no inbound access |

**Cursor GHES IPs to whitelist:**
```
184.73.225.134
3.209.66.12
52.44.113.131
```

**GHES Registration steps:**
1. Dashboard → Integrations → Advanced → GitHub Enterprise Server
2. Enter base URL of GHES instance (e.g., `https://git.yourcompany.com`)
3. Enter org name (must have admin privileges)
4. Click Register → choose app name
5. App appears in your GHES GitHub Apps list

### 3.3 GitHub App Permissions

Cursor GitHub App requests (principle of least privilege):

| Permission | Purpose |
|-----------|---------|
| **Repository access** | Clone code and create working branches |
| **Pull requests** | Create PRs and leave review comments |
| **Issues** | Track bugs and tasks discovered during reviews |
| **Checks and statuses** | Report code quality / test results as GitHub check runs |
| **Actions and workflows** | Monitor CI/CD pipelines and deployment status |

### 3.4 Cloud Agent Trigger via GitHub Comment

You can trigger a Cloud Agent directly from GitHub by commenting `@cursor` on any:
- **Pull request** — agent works on the PR's branch
- **Issue** — agent reads the issue and opens a PR with a fix/implementation

The agent:
1. Clones the repository
2. Reads the PR/issue description and all comments for context
3. Works on the task in an isolated VM
4. Pushes changes to the branch (for PRs) or creates a new branch + PR (for issues)
5. Posts a comment with results and a link

**Manual Bugbot trigger on PRs:**
- Comment `cursor review` to trigger a Bugbot review manually
- Comment `bugbot run` (alias)
- Comment `cursor review verbose=true` or `bugbot run verbose=true` for detailed debug logs

### 3.5 Bugbot — Automated PR Review

Bugbot automatically reviews PRs and posts comments with identified bugs, security issues, and code quality problems.

**How reviews work:**
- Bugbot analyzes the **PR diff** — only changed lines/files are reviewed
- Reads existing GitHub PR comments (top-level and inline) to **avoid duplicate suggestions** and build on prior feedback
- Posts inline code comments with issue descriptions and fix suggestions
- Each finding includes:
  - Issue title and description
  - Suggested fix
  - **"Fix in Cursor"** link — opens issue in Cursor IDE
  - **"Fix in Web"** link — opens at `cursor.com/agents` for web-based fix

**Review trigger modes:**
| Mode | When It Runs |
|------|-------------|
| **Automatic (default)** | Every time the PR is updated (new commits pushed) |
| **Manual only** | Comment `cursor review` or `bugbot run` on the PR |
| **Once per PR** | Runs on first update; skips subsequent commits |
| **Draft PRs** | Off by default; can be enabled per user |

### 3.6 Bugbot Configuration Hierarchy

Settings are merged and applied in this order (lower overrides higher for personal settings):

```
Team Rules (admin-defined, apply to all repos)
    ↓
Repository rules (learned + manual, per-repo)
    ↓
Project BUGBOT.md files (.cursor/BUGBOT.md in repo, including nested)
    ↓
User Rules (personal overrides)
```

**Individual user settings:**
- Run only when mentioned (`cursor review` / `bugbot run`)
- Run only once per PR
- Enable reviews on draft PRs

**Team admin settings (per repo):**
- Enable/disable Bugbot per repository
- Configure allow/deny lists for which contributors get reviewed
- Run only once per PR per installation
- Set effort level (Default / High / Custom)

### 3.7 Bugbot Rules System

**Three types of rules:**

#### Project Rules (`.cursor/BUGBOT.md`)
- Committed to the repository
- Bugbot always includes root `.cursor/BUGBOT.md`
- Also includes `.cursor/BUGBOT.md` files found while traversing upward from changed files (hierarchical scoping)

```
project/
  .cursor/BUGBOT.md          # Always included
  backend/
    .cursor/BUGBOT.md        # Included when reviewing backend files
    api/
      .cursor/BUGBOT.md      # Included when reviewing api/ files
  frontend/
    .cursor/BUGBOT.md        # Included when reviewing frontend files
```

#### Learned Rules
- Generated automatically from team's GitHub PR activity (comments, review patterns)
- Can be backfilled from repository history
- Teach Bugbot inline: comment `@cursor remember [fact]` on any PR
- Cursor auto-enables/disables rules based on ongoing team activity
- Managed in `cursor.com/dashboard/bugbot/repository-rules`

#### Manual Rules
- Created explicitly by admins in the Bugbot dashboard
- Schema:
  - **Name**: short rule title
  - **Rule content**: instructions (style gates, path restrictions, expectations)
  - **Scoped paths**: optional glob patterns (e.g., `src/components/**`); empty = whole repo

**Rule analytics per rule:**
| Metric | Description |
|--------|-------------|
| Issues found | Number of findings related to this rule |
| PRs reviewed | PRs where findings appeared |
| Accepted issues | Findings the team acted on |
| Acceptance rate | % of findings accepted |

**Rule examples:**

Security — flag `eval()` / `exec()`:
```
If any changed file contains /\beval\s*\(|\bexec\s*\(/i, add a blocking Bug
with title "Dangerous dynamic execution"
```

License compliance — block GPL dependencies:
```
If PR modifies package.json / requirements.txt etc., run License Scan.
If GPL-2.0/3.0 or AGPL-3.0 found, add blocking Bug "Disallowed license detected"
```

Tests required for backend:
```
If PR modifies server/** or api/** and has no changes in **/*.test.*,
add blocking Bug "Missing tests for backend changes"
```

### 3.8 Bugbot Autofix

When Bugbot finds issues in a PR review, Autofix can automatically spawn a Cloud Agent to fix them.

**How Autofix works:**
1. Bugbot completes a review and identifies bugs
2. Cloud Agent spawned automatically to analyze and fix reported issues
3. Fixes pushed to: existing branch OR a new branch (configurable)
4. Comment posted on the original PR with results and PR link

**Autofix modes:**

| Mode | Behavior |
|------|----------|
| **Off** | Autofix disabled; use manual "Fix in Cursor" / "Fix in Web" links |
| **Create New Branch** (recommended) | Fixes pushed to a new branch |
| **Commit to Existing Branch** | Fixes pushed directly to PR branch (max 3 attempts per PR to prevent loops) |

**Override hierarchy:**
- Team admin sets default mode for all team members
- Individual users can override in personal Bugbot settings
- `Use Installation Default` = follow team setting

**Requirements for Autofix:**
- On-demand usage (usage-based pricing) enabled
- Storage enabled (not in Legacy Privacy Mode)
- Agent model: uses "Default agent model" from Settings → Models

**Disable per-PR:**
- Comment `@cursor autofix off` on a specific PR to disable
- Comment `@cursor autofix on` to re-enable

### 3.9 Bugbot CI Check Statuses

Bugbot publishes a `Cursor Bugbot` GitHub check run for each review:

| Conclusion | Meaning |
|-----------|---------|
| `success` | No issues found; no unresolved Bugbot comments from earlier runs |
| `neutral` | Issues found, OR run cancelled by newer commit, OR internal error |
| `failure` | Issues found AND "fail on unresolved issues" is configured |

**Branch protection integration:**
- Require `Cursor Bugbot` check to ensure Bugbot runs before merge
- By default findings = `neutral` (does not block merge)
- Enable **fail-on-unresolved-issues** to make unresolved findings produce `failure` and block merge
- Bugbot Autofix creates a separate `Cursor Bugbot Autofix` check (uses `success` or `neutral` only)

### 3.10 Bugbot Analytics

Dashboard at `cursor.com/dashboard/bugbot` shows:
- Reviews run per repo/team
- Issues found and acceptance rates
- Per-rule analytics (issues found, PRs reviewed, accepted, acceptance rate)
- Repository-level enable/disable status

### 3.11 Bugbot Admin API

Admins can automate Bugbot configuration via REST API (requires Admin API Key as Bearer token). Rate limited to 60 req/min per team.

**Key endpoints:**

**Enable/disable a repository:**
```http
POST https://api.cursor.com/bugbot/repo/update
{ "repoUrl": "https://github.com/org/repo", "enabled": true }
```

**List all repositories with Bugbot settings:**
```http
GET https://api.cursor.com/bugbot/repos
```

**Manage user access (allowlist/blocklist mode):**
```http
POST https://api.cursor.com/bugbot/user/update
{ "username": "octocat", "allow": true }
```

Modes:
- **Allowlist** (`allow: true` = add to list = can use Bugbot)
- **Blocklist** (`allow: false` = add to blocklist = cannot use Bugbot)

Use case: integrate with internal access request portal for automated provisioning/de-provisioning.

### 3.12 GitHub Actions / CI Integration

Cursor CLI can run inside GitHub Actions workflows.

**Basic setup:**
```yaml
- name: Install Cursor CLI
  run: |
    curl https://cursor.com/install -fsS | bash
    echo "$HOME/.cursor/bin" >> $GITHUB_PATH

- name: Run Cursor Agent
  env:
    CURSOR_API_KEY: ${{ secrets.CURSOR_API_KEY }}
  run: agent -p "Your prompt here" --model gpt-5.2
```

**Two autonomy approaches:**

**Full autonomy** — agent controls git operations, API calls, external interactions:
```yaml
- name: Update docs
  run: |
    agent -p "You have full access to git, GitHub CLI, and PR operations."
```

**Restricted autonomy** (recommended for production) — agent only modifies files; CI handles git operations deterministically:
```yaml
- name: Generate updates (restricted)
  run: |
    agent -p "IMPORTANT: Do NOT create branches, commit, push, or post PR comments.
    Only modify files in the working directory."

- name: Publish (deterministic CI step)
  run: |
    git checkout -B "docs/${{ github.head_ref }}"
    git add -A
    git commit -m "docs: update for PR"
    git push origin "docs/${{ github.head_ref }}"
```

**Permission-based restrictions** via `permissions.json`:
```json
{
  "permissions": {
    "allow": ["Read(**/*.md)", "Write(docs/**/*)", "Shell(grep)"],
    "deny": ["Shell(git)", "Shell(gh)", "Write(.env*)", "Write(package.json)"]
  }
}
```

**Authentication:**
- Store `CURSOR_API_KEY` in GitHub repository/org secrets
- Pass via `env: CURSOR_API_KEY: ${{ secrets.CURSOR_API_KEY }}`

### 3.13 Automatic CI Failure Fixing

When a Cloud Agent creates a PR, it automatically monitors and tries to fix CI failures:

**Auto-fix triggers:** When a GitHub Actions check fails on a Cloud Agent PR

**Auto-fix skips when:**
- A human has pushed a new commit to the branch
- A follow-up message was sent to the agent
- The same check is already failing on the base branch (upstream issue)
- The PR has already had 10 CI-failure follow-up attempts

**Disable globally:**
- `cursor.com/dashboard/cloud-agents` → My Settings → disable "Automatically fix CI Failures"

**Disable per-PR:**
- Comment `@cursor autofix off` on the PR

**Re-enable per-PR:**
- Comment `@cursor autofix on`

**Manual fix request:**
- Comment `@cursor please fix the CI failures` for explicit one-off fix
- Comment `@cursor fix the CI lint check failure` to target specific checks

> Note: Automatic CI failure fixing currently requires a Teams plan; non-Teams accounts can still request fixes explicitly via PR comments.

### 3.14 PR Review Experience (Cursor 3.x)

As of Cursor 3.3 (May 7, 2026), a dedicated PR review UI is available:

**Tabs:**
- **Reviews tab** — inline review threads + top-level PR comments
- **Commits tab** — focused view of commit history for the PR
- **Changes tab** — file tree navigation + changes picker (better UX for large PRs)

**Additional context shown:**
- Reviewer status
- Pending review banners
- Quick-action pills for common next steps

**Split PRs feature:**
- Built-in quick action to split changes across multiple PRs
- Uses chat context to identify logical slices
- Defaults to independent PRs unless dependencies exist
- Creates backup snapshot before splitting
- Proposes a split plan for user approval

### 3.15 IP Allow List & Networking

**Git egress proxy IPs** (stable, used for all git traffic):
```
184.73.225.134
3.209.66.12
52.44.113.131
```

**Cloud Agent egress IPs** are published at:
```
https://cursor.com/docs/ips.json
```
(Use this API to dynamically check current ranges — they can change for scaling.)

**GitHub IP allow list setup (recommended):**
1. Enable "Allow access by GitHub Apps" in org Security settings
2. This inherits Cursor's pre-configured IP list automatically
3. Cursor updates the list; your org receives updates automatically

**Manual IP addition:**
- Use the git egress proxy IPs above if IdP-managed allowlists prevent GitHub App allowlists

### 3.16 UX Flow: End-to-End GitHub PR Lifecycle

```
Developer opens a PR
        │
        ▼
Bugbot triggered automatically (if enabled)
  - Analyzes PR diff
  - Reads all existing PR comments for context
  - Posts inline comments with findings
  - Publishes "Cursor Bugbot" check run
        │
        ▼
[Optional] Bugbot Autofix triggered
  - Cloud Agent spawned to fix issues
  - Fixes pushed to new/existing branch
  - Comment posted on PR
        │
        ▼
[Optional] Developer comments @cursor on the PR
  - Cloud Agent launched with PR context
  - Works on the task in isolated VM
  - Pushes changes to the branch
  - Posts comment with results
        │
        ▼
[Optional] CI check fails on Cloud Agent PR
  - Cloud Agent auto-monitors CI
  - Attempts to fix failures automatically
  - Max 10 auto-fix attempts per PR
        │
        ▼
Developer reviews PR in Cursor 3.x PR UI
  - Reviews tab (inline threads)
  - Changes tab (file tree)
  - Quick-action pills
        │
        ▼
PR merged (or split into multiple PRs)
```

---

## 4. Cloud Agents — Shared Foundation

Both the Slack App and GitHub App trigger **Cloud Agents**. Understanding the shared infrastructure is essential for replicating or adapting these patterns.

### 4.1 What is a Cloud Agent?

- Runs in an **isolated Ubuntu VM** in Cursor's AWS infrastructure
- Has a **full development environment**: cloned repos, installed dependencies, secrets, startup commands
- Can **build, test, and run** the changed software (not just edit files)
- Has **internet access** (configurable with network egress controls)
- Can run **multiple agents in parallel** (no local machine required)
- Supports **multi-repo environments** — agent can work across frontend, backend, infra repos simultaneously

**Access points:**
- Cursor Web (`cursor.com/agents`)
- Cursor Desktop (select "Cloud" in dropdown)
- **Slack** (`@cursor` mention)
- **GitHub** (comment `@cursor` on PR/issue)
- Linear (`@cursor` command)
- REST API (`api.cursor.com/v0/agents`)

### 4.2 Environment Setup

**Three configuration methods:**

1. **Agent-driven setup** (recommended for most teams)
   - Cursor's agent inspects the repo and sets up the environment automatically
   - After setup, take a snapshot for reuse

2. **Manual Dockerfile** (advanced)
   - Create `.cursor/Dockerfile` + `.cursor/environment.json`
   - Cursor builds the image using layer caching
   - Configure `install` (dependencies) and `start` (long-running processes) commands

3. **`environment.json` in-repo config**
   - Committed to `.cursor/environment.json`
   - Can reference snapshot IDs or Dockerfiles
   - Used at the commit the agent starts from

**Environment resolution priority:**
1. `.cursor/environment.json` in repository
2. Personal saved environment
3. Team saved environment

**Update command behavior:**
- Runs before each agent start to update dependencies (e.g., `npm install`)
- Must be **idempotent** (can run multiple times safely)
- Cursor caches the post-update state as a checkpoint for faster startup

**`AGENTS.md` file:**
- Cloud agents read `AGENTS.md` files in the repository
- Add a `## Cursor Cloud specific instructions` section with cloud-specific setup and testing instructions

### 4.3 Models & Max Mode

- Cloud Agents always run in **Max Mode** (no toggle to disable)
- Supported models can be queried via `/v0/models` API
- Default model configured in `cursor.com/dashboard/cloud-agents`
- Per-agent override: specify model in prompt (Slack: "with opus", API: `model` field)

### 4.4 MCP Support

- Cloud Agents support **MCP (Model Context Protocol)** servers
- Add via MCP dropdown in `cursor.com/agents`
- Supports **HTTP** (recommended) and **stdio** transports
- Supports **OAuth** per user (including for team-shared MCPs)
- Sensitive MCP config fields (env vars, headers, client secrets) are encrypted and cannot be read back after saving
- **HTTP MCPs**: tool calls proxied through backend; agent never sees raw credentials
- **Stdio MCPs**: server runs inside VM; agent has access to server env vars

### 4.5 Hooks Support

- Cloud agents run project hooks from `.cursor/hooks.json`
- Enterprise plans also run team hooks and enterprise-managed hooks
- Keeps formatters, audit scripts, and policy checks active in the cloud

### 4.6 Artifacts & Remote Desktop

**Artifacts created per agent run:**
- Screenshots (PNG)
- Videos (MP4) of agent activity
- Log references
- Can be embedded in GitHub PR descriptions (opt-in setting)
- Available via API (`/v0/agents/{id}/artifacts`) with presigned download URLs (valid 15 min)

**Remote desktop control:**
- Take control of the agent's VM desktop
- Test the modified software in a full dev environment without checking out the branch locally
- Hand control back to the agent at any time
- Agent can use mouse/keyboard to navigate the browser — enables full UI testing

### 4.7 Secrets Management

**Recommended: Cursor Secrets tab** (`cursor.com/dashboard/cloud-agents`)

Features:
- Key-value pairs encrypted at rest with KMS
- Exposed to agent as environment variables
- Scoped to user, team, or specific environment

**Redacted secrets:**
- Scanned in commits (rejected if accidentally committed)
- Redacted from model tool calls (not shown to models or stored in transcripts)

**Scoping options:**
- **User-scoped**: available to all your agents
- **Team-scoped**: available to all team agents
- **Environment-scoped**: only available to agents using one specific environment

**Special secrets:**
- `CURSOR_AWS_ASSUME_IAM_ROLE_ARN` — assume an IAM role instead of using long-lived AWS credentials
- TOTP secrets: agent can generate 6-digit codes with `oathtool --totp -b "$TOTP_SECRET"`

### 4.8 Security & Privacy

- **Signed commits**: Cloud Agent commits are signed with HSM-backed Ed25519 keys; appear as "Verified" on GitHub/GitLab
- **Privacy Mode**: no training on code; code retained only for running the agent
- **Secret redaction**: redacted secrets not shown to models or stored in transcripts
- **Code runs in AWS isolated VMs** and stored on VM disks only while agent is accessible
- **Prompt injection risk**: agent has internet access by default and auto-runs terminal commands; can be mitigated with network egress controls

### 4.9 Data Retention

| Data Type | Default Retention | Enterprise Option |
|-----------|------------------|-------------------|
| Conversation history | Indefinite | 90-day cap configurable |
| Environment snapshots | 90 days maximum | Same cap |

- Conversation history can be explicitly deleted via the Delete Agent API
- Custom retention policies available for select Enterprise teams (contact sales)

### 4.10 Network Access Controls

Three egress modes available at user, environment, and team level:

| Mode | Behavior |
|------|----------|
| **Allow all** | No restrictions |
| **Default + allowlist** | Default allowed domains + custom additions |
| **Allowlist only** | Only explicitly listed domains + Cursor core services |

**Enterprise lock:** Team admins can lock the network setting so individual users cannot override.

---

## 5. Cloud Agents REST API

### 5.1 v0 API Endpoints

Base URL: `https://api.cursor.com`
Auth: Basic authentication with API key as username, empty password

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/v0/agents` | GET | List all agents for authenticated user (paginated, filterable by PR URL) |
| `/v0/agents/{id}` | GET | Get agent status and metadata |
| `/v0/agents/{id}/conversation` | GET | Get full conversation history |
| `/v0/agents/{id}/artifacts` | GET | List artifacts (up to 100, agents < 6 months old) |
| `/v0/agents/{id}/artifacts/download` | GET | Get 15-min presigned S3 URL for artifact |
| `/v0/agents` | POST | Launch a new agent |
| `/v0/agents/{id}/followup` | POST | Add follow-up instruction to existing agent |
| `/v0/agents/{id}/stop` | POST | Pause a running agent (can be resumed via follow-up) |
| `/v0/agents/{id}` | DELETE | Permanently delete an agent |
| `/v0/me` | GET | Get info about the current API key |
| `/v0/models` | GET | List available model IDs |
| `/v0/repositories` | GET | List accessible GitHub repositories |
| `/v0/private-workers/pending-requests` | GET | List pending self-hosted pool requests (requires service account key) |

**Launch agent request body:**
```json
{
  "prompt": {
    "text": "Add a README.md with installation instructions",
    "images": [{ "data": "<base64>", "dimension": { "width": 1024, "height": 768 } }]
  },
  "model": "claude-4.5-sonnet-thinking",
  "source": {
    "repository": "https://github.com/org/repo",
    "ref": "main",
    "prUrl": "https://github.com/org/repo/pull/123"
  },
  "target": {
    "autoCreatePr": true,
    "openAsCursorGithubApp": false,
    "skipReviewerRequest": false,
    "branchName": "feature/add-readme",
    "autoBranch": true
  },
  "webhook": {
    "url": "https://yourserver.com/cursor-webhook",
    "secret": "minimum-32-character-secret-here"
  }
}
```

**Agent statuses:** `CREATING` → `RUNNING` → `FINISHED` / `ERROR`

### 5.2 Webhooks

When a webhook URL is provided at agent launch, Cursor POSTs to that URL on status changes (`FINISHED` or `ERROR`).

**Headers:**
| Header | Value |
|--------|-------|
| `X-Webhook-Signature` | `sha256=<HMAC-SHA256 signature>` |
| `X-Webhook-ID` | Unique delivery ID |
| `X-Webhook-Event` | Event type (currently only `statusChange`) |
| `User-Agent` | `Cursor-Agent-Webhook/1.0` |

**Payload:**
```json
{
  "event": "statusChange",
  "timestamp": "2024-01-15T10:30:00Z",
  "id": "bc_abc123",
  "status": "FINISHED",
  "source": { "repository": "...", "ref": "main" },
  "target": { "url": "...", "branchName": "...", "prUrl": "..." },
  "summary": "Added README.md with installation instructions"
}
```

**Best practices:**
- Always verify HMAC-SHA256 signature using raw request body
- Return 2xx immediately (webhooks may retry on non-2xx)
- Use HTTPS endpoints only

---

## 6. Automations System

Automations run Cloud Agents on a schedule or in response to events, without a human explicitly triggering them.

### 6.1 Trigger Types

| Category | Trigger | Description |
|----------|---------|-------------|
| **Scheduled** | Cron / preset schedule | Runs at a recurring time |
| **GitHub** | Draft PR opened | Draft pull request created |
| **GitHub** | PR opened | Non-draft PR created or draft marked ready |
| **GitHub** | PR pushed | New commits pushed to existing PR |
| **GitHub** | PR label changed | Label added/removed on PR |
| **GitHub** | PR merged | PR successfully merged |
| **GitHub** | PR commented | Someone comments on the PR |
| **GitHub** | Push to branch | Commits pushed to a branch outside a PR |
| **GitHub** | CI completed | GitHub/GitLab check completes on PR or branch |
| **GitLab** | (same events as GitHub) | All GitHub triggers mirrored for GitLab |
| **Slack** | New message in channel | Message in public channel (filterable by keyword/regex) |
| **Slack** | Channel created | New public channel created |
| **Webhook** | HTTP POST to private endpoint | External systems trigger via POST |
| **Linear** | Issue created | New Linear issue created |
| **Linear** | Status changed | Issue status changes |
| **Linear** | End of cycle | Linear cycle completes |
| **Sentry** | Issue created | New Sentry issue created |
| **Sentry** | Issue updated | Existing Sentry issue updated |
| **Sentry** | Any issue event | Catch-all for Sentry issue events |
| **PagerDuty** | Incident triggered | New PagerDuty incident |
| **PagerDuty** | Incident acknowledged | Incident acknowledged |
| **PagerDuty** | Incident resolved | Incident resolved |
| **PagerDuty** | Any incident event | Catch-all for PagerDuty |

### 6.2 Tools Available to Automations

| Tool | Description |
|------|-------------|
| **Open pull request** | Create a new PR on GitHub (requires repo) |
| **Comment on pull request** | Post top-level or inline code comments on the triggering PR |
| **Request reviewers** | Request PR reviewers using git history / memory to identify domain experts |
| **Send to Slack** | Send messages to a specific channel or let agent choose dynamically |
| **Read Slack channels** | Read-only access to list and read public channel messages |
| **MCP server** | Connect any MCP server for external tools and data |
| **Memories** | Read/write persistent notes across runs (stored as `MEMORIES.md`) |
| + All base Cloud Agent tools | Full filesystem, terminal, browser, etc. |

### 6.3 Automation Settings

| Setting | Options |
|---------|---------|
| **Model** | Any available Cloud Agent model |
| **Repositories** | Single repo, multi-repo environment, or no repo |
| **Triggers** | One or more (automation runs when any fires) |
| **Permissions** | Private / Team Visible / Team Owned |

### 6.4 Permission Scopes & Identity

| Scope | Who Can Manage | Who Can View | Runs As | Billing |
|-------|---------------|-------------|---------|---------|
| **Private** | Creator only | Creator only | Creator's auth | Creator's usage |
| **Team Visible** | Creator only | Team members | Creator's auth | Creator's usage |
| **Team Owned** | Team admins only | Team members | Team service account | Team's usage pool |

**GitHub identity for automation actions:**
- GitHub comments, review approvals, reviewer requests → runs as `cursor` bot
- Team-scoped: PRs opened as `cursor` bot
- Private: PRs opened as the creating user's GitHub account
- Slack messages: sent as Cursor bot

**Important:** Promoting Private/Team Visible → Team Owned changes the identity. Regenerate webhook API keys and reconfigure OAuth-based MCPs after promotion.

---

## 7. Billing Model

| Feature | Billing Basis |
|---------|--------------|
| Slack-triggered Cloud Agents | API pricing for selected model (usage-based) |
| GitHub-triggered Cloud Agents | API pricing for selected model (usage-based) |
| Bugbot reviews | Per-review usage billing (as of May 2026 pricing update) |
| Bugbot Autofix | Cloud Agent credits at plan rates |
| Automations | Cloud Agent credits (Private/Team Visible billed to creator; Team Owned billed to team pool) |
| GitHub Actions / CLI | API pricing for selected model |

**Setup requirement:** Usage-based (on-demand) pricing must be enabled. Users set a spend limit when first using Cloud Agents.

---

## 8. Key Differences from Typical Integrations

| Dimension | Cursor's Approach |
|-----------|------------------|
| **Agent execution** | Isolated Ubuntu VMs (not serverless functions) — full dev environment |
| **Code checkout** | Actual git clone with real branches and PRs |
| **CI awareness** | Agent auto-monitors and fixes CI failures on its own PRs |
| **Thread context** | Reads entire Slack thread (not just the mention message) |
| **Repository routing** | Multi-signal routing (message content + recent activity + rules + channel defaults) |
| **Security** | HSM-signed commits, KMS-encrypted secrets, redacted secrets never shown to models |
| **PR artifacts** | Screenshots, videos, logs attached to PRs as proof of work |
| **Remote desktop** | Users can take over agent's VM desktop for manual testing |
| **Multi-repo** | Single agent can work across multiple repos simultaneously |
| **MCP integration** | Both Slack and GitHub workflows have access to configured MCP tools |

---

## 9. Planning Notes — What to Consider When Building Our Own

When adapting these patterns for our own Slack and GitHub apps, key areas to address:

### Slack App
- **OAuth scope selection** — match the permissions list (section 2.13) carefully; `reactions:write` is important for ⏳✅❌ UX
- **Thread context extraction** — fetch full thread history before passing context to backend agent
- **Repository routing logic** — implement the multi-signal routing pipeline (message → recent activity → routing rules → channel default → personal default)
- **Channel-level settings storage** — per-channel default repository that overrides user-level defaults
- **Routing rules management UI** — keyword → repo mapping that teams can configure
- **Status feedback loop** — update Slack reactions and post messages at each lifecycle stage (starting, running, complete, error)
- **Multi-agent threading** — handle multiple agents in the same thread; `@Cursor agent` force-creates vs. follow-up semantics
- **Follow-up instruction queuing** — queue messages while agent is running; drain queue after each step
- **Privacy settings** — per-user setting for summary display in normal vs. external channels

### GitHub App
- **Webhook receiver** — receive GitHub webhooks for PR events (opened, pushed, commented, merged, CI status)
- **Bugbot-style review pipeline** — diff analysis → comment posting with inline code references
- **Check run publishing** — create `Cursor Bugbot`-style check runs via GitHub Checks API
- **@mention parsing** — detect `@cursor` comments and extract task description for agent
- **Auto CI fix loop** — monitor check run completions on agent PRs; trigger fix agent if failure; implement 10-attempt cap
- **Rules system** — support for file-based rules (`.cursor/BUGBOT.md`), learned rules from PR history, manual admin rules
- **Autofix** — spawn sub-agent to fix Bugbot findings; push to new or existing branch
- **PR artifact embedding** — option to post screenshots/videos in PR description
- **GHES / self-hosted** — networking options (IP whitelist, reverse proxy tunnel) for enterprise environments
- **Admin API** — REST endpoints for managing per-repo and per-user access programmatically

### Shared Infrastructure
- **Cloud Agent VM orchestration** — provision isolated VMs, clone repos, manage lifecycle
- **Environment snapshot system** — build, cache, and reuse VM states
- **Secrets vault** — KMS-encrypted key-value store with per-user/team/environment scoping; redaction scanning on commits
- **Webhook outbound system** — post status change payloads with HMAC-SHA256 signatures
- **Artifact storage** — S3 (or equivalent) with presigned URL generation
- **Network egress controls** — per-user/environment/team domain allowlists; Enterprise lock
- **Automations engine** — event-driven agent launcher supporting all trigger types; memories persistence

---

*Last updated: May 20, 2026. Source: Cursor official documentation at cursor.com/docs.*
