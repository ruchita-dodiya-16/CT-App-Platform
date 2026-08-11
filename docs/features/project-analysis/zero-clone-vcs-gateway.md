---
title: Zero-Clone VCS Content Gateway
tags: [project-analysis, zero-clone, vcs, rate-limiting, redis, caching, compliance, vfs, gdpr, soc2]
---

# Zero-Clone VCS Content Gateway

## Why Zero-Clone

The platform no longer clones customer repositories to disk. All source code is retrieved **on-demand** from VCS provider APIs (GitHub, Azure DevOps) and cached ephemerally in Redis with a 2-hour TTL.

This eliminates a large class of compliance concerns:

- Customer source code is **never written to the platform's persistent storage**.
- Workers process code in-memory only; data vanishes with the Redis TTL.
- Reduced scope for SOC 2, GDPR, ISO 27001, and HIPAA (see [Compliance](#compliance-implications) section).

The `repos/` directory under `project_workspace/` is no longer created. The `github_cloning.py` and `project_git_helper.py` modules remain on-disk only as **deprecated stubs** for rollback safety; they emit `DeprecationWarning` on every call.

---

## Architecture Overview

```mermaid
flowchart TD
    CeleryTask["Celery Analysis Task"]
    VFSMgr["VFSSessionManager\n(per-process singleton)"]
    VFSCtx["VFSAnalysisContext\n(per-analysis-run)"]
    ContentSvc["VCSContentService\n(per-process singleton)"]
    RateLimiter["VCSRateLimiter\n(per-process singleton)"]
    Redis["Redis\nvcs:tree:* / vcs:file:*\n(2 h TTL)"]
    VCSPlugin["VCS Plugin\n(GitHub / Azure DevOps)"]
    VCSAPI["External VCS API\n(GitHub / Azure DevOps)"]
    Agent["Analysis Agents\n(Meta Orchestrator etc.)"]
    VFSTools["VFS MCP Tools\nvfs_read_file / vfs_glob etc."]

    CeleryTask -->|"create_analysis_context()"| VFSMgr
    VFSMgr -->|"init_repo_session() × N repos"| ContentSvc
    ContentSvc -->|"acquire(provider, org_id)"| RateLimiter
    RateLimiter -->|"semaphore + backoff"| VCSPlugin
    VCSPlugin -->|"HTTPS API call"| VCSAPI
    ContentSvc <-->|"get/set tree+file blobs"| Redis
    VFSMgr --> VFSCtx
    VFSCtx -->|"register_vfs_context()"| VFSTools
    Agent -->|"tool call"| VFSTools
    VFSTools -->|"read_file / glob_files etc."| ContentSvc
```

---

## Components

### VCSContentService

**File:** `backend/services/vcs_content_service.py`

The central gateway. One singleton instance per process, shared across all analysis runs. Each analysis run gets one or more `RepoSession` objects (one per repository), created via `init_repo_session()`.

#### Session Lifecycle

```python
from services.vcs_content_service import get_vcs_content_service

svc = get_vcs_content_service()

# 1. Create a session — fetches/caches the tree index (1 API call)
session = await svc.init_repo_session(
    org_id=42,
    owner="acme-corp",
    repo="api-service",
    ref="abc1234",        # resolved commit SHA
    provider="github",
)

# 2. Use the session for all file operations
content = await svc.read_file(session, "src/auth/jwt.py")
matches = await svc.grep_files(session, r"SECRET_KEY", file_glob="**/*.py")
paths   = await svc.glob_files(session, "**/*.yaml")
listing = await svc.list_directory(session, "src/")
batch   = await svc.read_files_batch(session, ["a.py", "b.py"])
```

#### Redis Caching Strategy

| Cache type | Redis key pattern | TTL |
|---|---|---|
| Repo tree index | `vcs:tree:{org_id}:{owner}/{repo}:{sha[:8]}` | 2 hours |
| File blob | `vcs:file:{org_id}:{owner}/{repo}:{sha[:8]}:{path_hash}` | 2 hours |
| Rate-limit state | `vcs:ratelimit:{provider}:{org_id}` | 1 hour |

**Tree fetch is 1 API call per repo per analysis run.** Subsequent file reads that hit Redis cost 0 API calls. File reads that miss Redis each cost 1 API call but the result is immediately cached for the remainder of the 2-hour window.

On Redis failure all operations continue via direct API calls (fail-open). Files are never written to local disk.

#### Binary and Large-File Filtering

Files are excluded from the tree index (and never fetched) if:

- Their extension is in the known binary set (`.png`, `.jpg`, `.pdf`, `.zip`, `.exe`, `.dll`, `.so`, `.pyc`, `.mp4`, `.db`, `.sqlite`, and ~30 others).
- Their `size` field in the VCS API tree response exceeds **512 KB**.

Agents will receive a `FileNotFoundError` if they attempt to read an excluded path.

#### File Operations Reference

| Method | Description |
|---|---|
| `init_repo_session(org_id, owner, repo, ref, provider)` | Create session; fetch/cache tree index |
| `read_file(session, path)` | Read single file; check Redis L1 first |
| `read_files_batch(session, paths)` | Concurrent multi-file fetch; skips failures silently |
| `glob_files(session, pattern)` | fnmatch glob over in-memory tree; no API calls |
| `grep_files(session, pattern, file_glob)` | Regex search; fetches file content on demand |
| `list_directory(session, path)` | List immediate children from in-memory tree; no API calls |

---

### VFSSessionManager and VFSAnalysisContext

**File:** `backend/project_analysis/vfs_session.py`

The session manager is the per-process registry that ties analysis runs to their `VFSAnalysisContext` objects. An analysis context holds one `RepoSession` per repository.

```
Analysis task start
  └─ VFSSessionManager.create_analysis_context(analysis_id, repos, org_id)
       └─ VCSContentService.init_repo_session() × N
       └─ stores VFSAnalysisContext keyed by analysis_id

Agent execution (via VFS tools)
  └─ VFSSessionManager.get_context(analysis_id)
       └─ VFSAnalysisContext.get_session(full_name)
       └─ VCSContentService.read_file(session, path)

Analysis task end
  └─ VFSSessionManager.remove_context(analysis_id)
       └─ evicts Redis cache keys for all sessions
```

`VFSAnalysisContext.to_repo_context_list()` produces the `cloned_repos`-compatible payload passed to the Meta Orchestrator:

```python
[
    {
        "full_name": "acme-corp/api-service",
        "vfs_session_id": "uuid",
        "ref": "abc1234",
        "owner": "acme-corp",
        "repo": "api-service",
    },
    ...
]
```

---

### VFS MCP Tools

**File:** `backend/project_analysis/vfs_tools.py`

Seven `@tool`-decorated functions exposed to analysis agents. They replace all direct filesystem reads that previously operated on git-cloned working trees.

| Tool | Arguments | Description |
|---|---|---|
| `vfs_read_file` | `analysis_id`, `repo_full_name`, `path` | Read a single file's text content |
| `vfs_glob` | `analysis_id`, `repo_full_name`, `pattern` | fnmatch glob over repo tree; returns list of paths |
| `vfs_grep` | `analysis_id`, `repo_full_name`, `pattern`, `file_glob?` | Regex search; returns `[{path, line, content}]` |
| `vfs_list_directory` | `analysis_id`, `repo_full_name`, `path?` | List directory entries from tree index |
| `vfs_read_files_batch` | `analysis_id`, `repo_full_name`, `paths` | Batch file read; returns `{path: content}` map |
| `vfs_get_repo_info` | `analysis_id`, `repo_full_name` | Return session metadata (ref, provider, tree size) |
| `vfs_list_repos` | `analysis_id` | List all repos available in this analysis context |

Tools are registered per-analysis-run via `register_vfs_context(analysis_id, context)` and unregistered after the run via `unregister_vfs_context(analysis_id)`.

---

### PR Analysis VFS Context

During PR analysis, the VFS context is populated differently from baseline analysis:

| Repo | VFS ref used | Reason |
|------|-------------|--------|
| PR's own repo | `head_sha` (PR head commit) | Agents must see post-PR code to assess impact |
| Other project repos | `default_branch` | Context for cross-repo impact analysis |

All project repositories are registered in the context (not just the PR's repo), enabling agents to assess whether the PR affects other services, shared APIs, or infrastructure repos.

VFS context setup failure is a **hard error** — the PR analysis run is marked FAILED immediately rather than silently proceeding without source access. This prevents low-quality analysis results from appearing as successful runs.

**Known limitation:** The VFS context registry is keyed by `project_id`. If two PR analyses for the same project run simultaneously (different PR numbers), they share a registry slot. In practice this is rare due to the per-PR Redis lock, but concurrent PRs on the same project may see inconsistent context. A future improvement will key the registry by `(project_id, pr_number)`.

---

## VCS Rate Limiting

**File:** `backend/services/vcs_rate_limiter.py`

The `VCSRateLimiter` governs **outbound** requests from the platform to external VCS APIs. It is entirely separate from the inbound HTTP rate limiting middleware (`RateLimitMiddleware`).

### Two-Layer Control

```
Layer 1 — Concurrency semaphore
  asyncio.Semaphore(MAX_CONCURRENT_PER_ORG=10) per (provider, org_id)
  At most 10 in-flight VCS API requests per org at any time.
  Prevents accidental burst floods regardless of the token budget.

Layer 2 — Adaptive token-bucket backoff
  Tracks remaining, limit, reset_at from VCS API response headers.
  When remaining < BACKOFF_THRESHOLD (100):
    wait = max(0, reset_at − now())
    await asyncio.sleep(wait)   ← sleeps until the window resets
  If already past the reset window: micro-backoff of 0.5 s.
```

### Request Flow

```
VCSContentService.read_file()
  └─ limiter.acquire("github", org_id=42)     ← acquires Semaphore(10)
       └─ _maybe_backoff()
            remaining < 100?
              yes → sleep(max(0, reset_at − now()) or 0.5)
              no  → continue immediately
  └─ plugin.get_file_content(token, ...)       ← VCS API call
  └─ limiter.update_from_headers("github", 42, response.headers)
       reads X-RateLimit-Remaining → state.remaining
       reads X-RateLimit-Reset     → state.reset_at
       reads X-RateLimit-Limit     → state.limit
       persists to Redis vcs:ratelimit:github:42 (TTL 3600 s)
  └─ Semaphore released
```

### Header Parsing

The limiter accepts both canonical and lowercase header names:

| Header (canonical) | Header (lowercase) | Field updated |
|---|---|---|
| `X-RateLimit-Remaining` | `x-ratelimit-remaining` | `state.remaining` |
| `X-RateLimit-Reset` | `x-ratelimit-reset` | `state.reset_at` (Unix epoch) |
| `X-RateLimit-Limit` | `x-ratelimit-limit` | `state.limit` |

Missing headers are silently ignored. Invalid values are caught and logged at `DEBUG` level.

### Redis Persistence

State is written to `vcs:ratelimit:{provider}:{org_id}` (TTL 3600 s) after every API response. This means all Celery workers processing the same org share one rate-limit budget — avoiding a scenario where worker A and worker B each believe they have `remaining=5000` and together send 10,000 requests.

On Redis failure the limiter continues with in-memory state (fail-open). Logs at `DEBUG` level only.

### Configuration Constants

| Constant | Value | Description |
|---|---|---|
| `MAX_CONCURRENT_PER_ORG` | `10` | Max concurrent VCS API requests per (provider, org_id) |
| `BACKOFF_THRESHOLD` | `100` | Remaining budget below which adaptive sleep kicks in |
| `_TREE_TTL` | `7200` s | Redis TTL for repo tree index |
| `_FILE_TTL` | `7200` s | Redis TTL for file blob content |

### Usage Example

```python
from services.vcs_rate_limiter import get_rate_limiter

limiter = get_rate_limiter()

async with limiter.acquire("github", org_id=42):
    response = await httpx_client.get(url, headers=auth_headers)
    limiter.update_from_headers("github", 42, response.headers)
    # process response.json()
```

### Org Isolation

Each `(provider, org_id)` pair has its own independent semaphore and token-bucket state. Org A exhausting its GitHub budget has zero impact on Org B's analysis jobs.

---

## Compliance Implications

| Framework | Requirement addressed |
|---|---|
| **SOC 2 Type II** | No customer code stored at rest; reduces data retention scope |
| **GDPR** | No copy of potentially personal source data persisted beyond the Redis TTL (~2 h); no code in backups |
| **ISO 27001** | Reduced attack surface; ephemeral in-memory/Redis-only data handling |
| **HIPAA** | No PHI-adjacent source code ever written to worker disk |

### What the platform does NOT store

- No git objects, packfiles, or working-tree checkouts on any volume
- No file content in PostgreSQL
- No file content in RabbitMQ messages
- File blobs exist only in Redis with a 2-hour TTL (and only while an analysis run is active)

### What IS retained

- Analysis artifacts (`threat_model.json`, `architecture.mermaid`, etc.) — these contain *findings*, not source code
- Metadata (repo names, commit SHAs, analysis run IDs) — stored in PostgreSQL as normal operational data

---

## Testing

| Suite | File | Tests | Coverage |
|---|---|---|---|
| Unit — rate limiter | `test_vcs_rate_limiter.py` | 22 | 100% |
| Unit — content service | `test_vcs_content_service.py` | 62 | 94.9% |
| Unit — VFS session | `test_vfs_session.py` | 17 | 100% |
| Unit — VFS tools | `test_vfs_tools.py` | 35 | 98.1% |
| Unit — GitHub content API | `test_github_content_api.py` | 20 | — |
| Unit — Azure content API | `test_azure_content_api.py` | 23 | — |
| Integration — baseline pipeline | `test_baseline_zero_clone.py` | 1 pass / 6 xfail* | — |
| Integration — PR pipeline | `test_pr_analysis_zero_clone.py` | 11 | — |
| Integration — E2E VFS pipeline | `test_vfs_pipeline_e2e.py` | 19 | — |
| Integration — rate-limit resilience | `test_rate_limit_resilience.py` | 25 | — |
| **Total** | | **235 tests** | **97.4% unit avg** |

\* 6 `xfail` tests track Phase 4a: baseline Celery task (`_run_baseline_analysis_impl`) still calls the deprecated clone path. See [Pending Work](#pending-work-phase-4a).

Full validation results: `backend/tests/ZERO_CLONE_VALIDATION_REPORT.md`

---

## Pending Work (Phase 4a)

The baseline analysis Celery task (`backend/tasks/pr_analysis_tasks.py` → `_run_baseline_analysis_impl`) still calls `clone_project_repositories_for_org`. This is the final migration step:

```python
# Phase 4a target — replace this:
await clone_project_repositories_for_org(org_id, repos, workspace_dir)

# With this:
ctx = await VFSSessionManager().create_analysis_context(
    analysis_id=run_id,
    repos=repo_list,
    org_id=org_id,
)
```

Six `xfail` tests in `test_baseline_zero_clone.py` track this. They will automatically switch to passing once Phase 4a is complete. No other component needs changes.

---

## Related Documentation

- [Project Analysis — Overview](overview.md) — pipeline stages and agent behavioral contracts
- [Rate Limiting — Developer Guide](../rate-limiting/developer-guide.md) — VCS rate limiting detail + HTTP API rate limiting
- [Plugin System — Developer Guide](../plugin-system/developer-guide.md) — implementing VCS content API methods in a new plugin
- [Platform Architecture](../../platform/architecture.md) — where VCS Content Gateway fits in the service topology
- [Security and Compliance](../../platform/security.md) — full compliance posture including zero-clone data handling

---

## Troubleshooting

### "ERROR: No VFS context registered for project X"
**Cause:** VFS context setup failed before the agent run, or `register_vfs_context` was not called.
**Fix:** Check Celery worker logs for `"VFS context setup FAILED"` errors. Common causes:
- VCS credentials expired or revoked — reconnect the GitHub/Azure DevOps integration
- Repository not accessible — verify the app installation covers all project repos
- Redis unavailable — check Redis connectivity

### "ERROR: Repo 'owner/repo' not found in VFS context"
**Cause:** The agent is trying to read a repo that was not registered in the VFS context.
**Fix:** Verify all project repos are registered. This may occur if a new repo was added to the project after the VFS context was created.

### PR analysis completes but findings are empty or low quality
**Cause:** Agents analyzed only the diff text without source code context.
**Fix:** Check logs for `"VFS context has no repo sessions"`. This indicates the VCS tree fetch failed — verify credentials and repo access.

### "TypeError: got an unexpected keyword argument 'paths'" (historical)
**Cause:** Pre-fix bug where the `vfs_read_files_batch` wrapper passed `paths=` but the function expected `paths_csv=`.
**Status:** Fixed. The function now accepts `paths: List[str]` directly.

### "ERROR: Repo '' not found in VFS context" (historical)
**Cause:** Pre-fix bug where agent prompts documented `repo_full_name=` but tools expected `repo=`. The LLM passed an empty string.
**Status:** Fixed. All prompts now correctly document the `repo=` parameter name.
