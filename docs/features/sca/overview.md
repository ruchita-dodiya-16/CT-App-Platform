---
title: SCA — Dependency verification (verify_dependencies)
tags: [sca, dependencies, osv, mcp, supply-chain, security, npm, pypi]
---

# Software composition analysis (SCA)

**SCA** is the platform’s deterministic dependency gate. A single entry point — **`verify_dependencies`** — runs the same engine for **IDE / MCP** calls and for **pull-request** checks. There is no separate CLI or ad-hoc tooling; agents and automation call the MCP tool or the REST route and receive a structured **`VerifyDependenciesResult`**.

For how this sits next to intent, plan, diff, and graph review, see the [MCP Security Layer overview](../mcp-security/overview.md).

---

## What it does

1. **Resolves** each requested dependency (npm / PyPI ecosystems) against registry metadata and **OSV** advisories.
2. **Matches vulnerabilities to the resolved version** using version-range intersection — a package is only flagged for a known vulnerability when the **requested / resolved range** actually intersects the advisory’s affected ranges (not merely “this package has some advisory somewhere”).
3. **Emits a verdict**: `allow`, `warn`, or `block`, with **`blocked_packages`**, **`risky_packages`**, optional **`safer_versions`** / **`safer_alternatives`**, and human-readable **`reasons`**.
4. **Trust and supply-chain signals** use a **trust scorecard**: popular packages and benign patterns (for example `@types/*`) contribute positive trust; unknown metadata stays neutral. **Warn** is reserved for stronger combinations of weak signals (not every missing metadata field alone).

Responses include **`metadata.engine_version`**, provenance fields (`checked_at`, `data_sources`, `cache_hit`), and—when optional analysis runs—**`metadata.engine_capabilities`** (for example transitive graph or static reachability) and optional **`metadata.graph`** for lockfile-derived context.

---

## Optional deterministic extensions (feature flags)

The core verdict logic above is unchanged when extra modules are off. On the **backend**, optional flags enable additional **deterministic** signals (no LLM in the core engine path):

| Capability | Purpose |
|------------|---------|
| Transitive lockfile analysis | Parse supported lockfiles into a dependency graph for broader coverage and path context. |
| Exploitability enrichment | Attach EPSS and CISA KEV signals to advisory references where configured. |
| Static reachability | Add usage hints from repository source files; **does not** change verdict or blocked/warn classification. |

These modules are **additive**: they do not replace OSV/registry matching and must not flip verdicts based solely on exploitability or reachability labels. See [Environment variables — MCP and SCA](../../development/environment-variables.md#mcp-security-layer-sca) for flag names and defaults.

---

## When to call `verify_dependencies`

!!! warning "Mandatory pre-install gate (MCP)"
    For **`source: "mcp"`**, the agent **must** call **`verify_dependencies`** with the **full resolved package list** (names and versions / specifiers) **before** running **`pip install`**, **`npm install`**, **`poetry install`**, **`uv sync`**, or equivalent. Sending only a manifest path (for example `requirements.txt` alone) without expanding **`packages`** is invalid for `pip install -r` style flows — the backend requires the concrete dependency set you intend to install.

For **`source: "pr"`**, the PR pipeline supplies parsed lockfile / manifest data; caps differ (see below).

---

## MCP tool and HTTP API

| Surface | Identifier | Backend route |
|---------|------------|---------------|
| MCP (gateway) | `verify_dependencies` | `POST /v1/mcp_security/verify_dependencies` |
| HTTP | — | Same path |

- **Authentication**: same as other MCP security routes — bearer token and **`governance:analyze`**.
- **Gateway registration**: the MCP tool appears only when **`MCP_SECURITY_V1_ENABLED=true`** on the gateway **and** **`MCP_SECURITY_SCA_ENABLED=true`** (same flag must be **true** on the backend for the HTTP route).
- **Router mount**: `/v1/mcp_security/*` is included only when **`MCP_SECURITY_V1_ENABLED=true`** on the backend (see [Environment variables](../../development/environment-variables.md#mcp-security-layer-sca)).

---

## Request shape (`VerifyDependenciesRequest`)

| Field | Notes |
|-------|--------|
| `source` | `"mcp"` or `"pr"`. |
| `install_command` | Required when `source` is `"mcp"`. The exact install command the user asked for (UTF-8 cap 8 KiB). |
| `package_manager` | `npm`, `pip`, `poetry`, `uv`, or `unknown`. |
| `packages` | Non-empty list of **`DependencyRequest`** objects (see below). Max **100** entries for `mcp`, **200** for `pr`. |
| `project_context` | Optional repo / branch hints (`repo_full_name`, `branch`, `base_branch`). |

Each **package** entry:

| Field | Notes |
|-------|--------|
| `ecosystem` | `npm`, `pypi`, or `unknown`. |
| `name` | Package name (normalized per ecosystem). |
| `requested_specifier` | Range or version string as requested (optional). |
| `resolved_version` | Concrete resolved version when known (strongly recommended for accurate OSV matching). |
| `dependency_group` | `runtime`, `dev`, `optional`, `transitive`, or `unknown`. |
| `source_file` | Optional path hint (lockfile / manifest). |

Canonical models: `backend/services/sca/models.py` and API mirrors in `backend/api/v1/schemas/mcp_security.py`.

---

## Response shape (`VerifyDependenciesResult`)

| Field | Meaning |
|-------|---------|
| `verdict` | `allow` \| `warn` \| `block` |
| `summary` | Short narrative for logs and UI. |
| `blocked_packages` | Hard stops (vuln, policy, malicious / typosquat patterns, etc.). |
| `risky_packages` | Non-blocking trust / hygiene issues surfaced as **warn**. |
| `safer_versions` | Suggested specifiers that satisfy constraints where the engine can derive them (especially when OSV lists fixed versions intersecting your range). |
| `safer_alternatives` | Safer package substitutions when applicable. |
| `reasons` | Rolled-up reason strings (bounded list). |
| `metadata` | `checked_at`, `engine_version`, `data_sources`, `cache_hit`, optional `engine_capabilities`, optional `graph`. |

Each **`PackageFinding`** includes:

- **`reason_codes`**: machine-readable tags from the engine’s vocabulary (for example `known_vulnerability`, `possible_typosquat`, `limited_maintainer_signal`, `license_metadata_incomplete`, `provenance_metadata_incomplete`, …).
- **`confidence`**: `high`, `medium`, or `low` — how strongly the engine weighs that finding.
- **`advisories`**: OSV-linked references (`id`, `severity`, `fixed_versions`, `url`) when relevant.

---

## Reason codes (current union)

The engine uses a fixed union of **`REASON_CODE`** values (see `services/sca/models.py`). Highlights:

- **Vuln / integrity**: `known_vulnerability`, `malicious_package`, `possible_typosquat`, `package_not_in_registry`, `yanked_or_withdrawn`, `deprecated_for_security`, `org_policy_blocked`.
- **Trust / hygiene**: `new_package`, `low_adoption`, `provenance_metadata_incomplete`, `limited_maintainer_signal`, `license_metadata_incomplete`, `unpinned_unverified_latest`.
- **Operational**: `unsupported_ecosystem`, `parser_uncertain`.

Older informal labels were replaced with the **`limited_maintainer_signal`**, **`license_metadata_incomplete`**, and **`provenance_metadata_incomplete`** codes for clearer, scorecard-driven semantics.

---

## PR pipeline

When a pull request touches dependency manifests or lockfiles, the **PR analysis** task path can invoke the **same** `verify_dependencies` engine with **`source: "pr"`** and persist governance-style feedback (for example review comments). This reuses PR-scoped package caps and avoids duplicating a second scanner implementation.

See [Project analysis overview](../project-analysis/overview.md) for the broader threat-modeling pipeline; SCA is the **dependency-only** slice of supply-chain risk.

---

## Code map

| Area | Path |
|------|------|
| Engine | `backend/services/sca/engine.py` |
| Version / OSV intersection | `backend/services/sca/versioning.py` |
| Domain models | `backend/services/sca/models.py` |
| HTTP route + tracing | `backend/api/v1/routes/mcp_security.py` |
| API schemas | `backend/api/v1/schemas/mcp_security.py` |
| MCP tool + Zod | `mcp-gateway/src/mcpServer.ts` |
| Tests | `backend/tests/services/sca/`, `backend/tests/api/test_mcp_security_routes.py` |

---

## See also

- [MCP Security Layer — overview](../mcp-security/overview.md)
- [MCP Security — developer guide](../mcp-security/developer-guide.md)
- [MCP setup (IDE)](../ide-integration/mcp-setup.md)
- [Environment variables — MCP and SCA](../../development/environment-variables.md#mcp-security-layer-sca)
- [API reference — MCP Security](../../platform/api-reference.md#mcp-security-v1)
