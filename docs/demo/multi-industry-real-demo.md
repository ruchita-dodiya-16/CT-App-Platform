# Multi-Industry Real Demo Runbook

This runbook operates the stable CognitivTrust multi-industry demo: eight demo organizations populated from industry packs, connected to live external providers, seeded into Brain/governance surfaces, and verified through platform APIs.

Use this during setup and live demos. Keep secrets out of git, docs, screenshots, terminal recordings, and chat.

## Prerequisites

- Repo checked out at `/Users/jimiljoshi/platform`.
- Python 3 with backend dependencies available.
- Platform API, Postgres, Brain services, Neo4j, Celery/backfill workers, and frontend running.
- A platform auth token for verification and UI demo access. `verify.py` reads `--token`, `DEMO_VERIFY_TOKEN`, `CT_AUTH_TOKEN`, or a token value from the secrets file.
- A real `backend/demo_seed/secrets.demo.yaml`, copied from `backend/demo_seed/secrets.demo.example.yaml` and filled locally.
- Public webhook URL reachable by GitHub/Azure DevOps, Slack, Jira/Linear, Notion/Confluence, and IDE webhook sources if inbound provider events are part of the run.
- Human-provisioned external accounts/apps/workspaces. The seeders do not create OAuth apps, approve app installs, grant enterprise permissions, create Slack apps, create Atlassian sites, create Linear/Notion workspaces, or provision Azure DevOps organizations.

## No-Secret Policy

- Do not commit `backend/demo_seed/secrets.demo.yaml`, provider tokens, app secrets, signing secrets, webhook secrets, PATs, OAuth refresh tokens, or copied API responses containing credentials.
- Use `backend/demo_seed/secrets.demo.example.yaml` for docs, dry-runs, reviews, and screenshots.
- Prefer `--dry-run` until all required slots are populated. Dry-run output is masked by the demo tooling.
- If a token appears in logs, rotate it before the live demo.

## Human-Provisioned Checklist

For each demo org, a human must provision the external workspace and paste credentials into `secrets.demo.yaml`:

- GitHub org or Azure DevOps organization/project with app or token access to create/update demo repos.
- Slack workspace with bot token, team ID/name, signing secret, and permission to create channels/post messages.
- Jira Cloud or Linear workspace with project/team IDs and issue creation permissions.
- Confluence space or Notion parent page with page creation permissions.
- Cursor or Claude Code hook/API token for posting IDE traces through the governance analyze endpoint.
- Platform org IDs matching the target demo tenants. Defaults are in `org.yaml`, but real runs should pin the intended `org_id` in `secrets.demo.yaml`.

## Industry And Plugin Map

| Industry | Demo org | Org ID | Code | Chat | Tickets | Docs | IDE |
| --- | --- | ---: | --- | --- | --- | --- | --- |
| `fintech` | ClosingDesk Inc. | 1 | GitHub | Slack | Jira | Confluence | Cursor |
| `healthcare` | CareBridge Health | 2 | GitHub | Slack | Jira | Confluence | Claude Code |
| `ecommerce` | CartPilot Commerce | 3 | GitHub | Slack | Linear | Notion | Cursor |
| `saas` | NimbleOps Cloud | 4 | GitHub | Slack | Linear | Notion | Cursor |
| `insurance` | HarborShield Insurance | 5 | Azure DevOps | Slack | Jira | Confluence | Cursor |
| `govpublic` | CivicFlow Public Services | 6 | Azure DevOps | Slack | Jira | Confluence | Claude Code |
| `manufacturing` | ForgeLine Manufacturing | 7 | Azure DevOps | Slack | Jira | Confluence | Cursor |
| `media` | SignalWave Media | 8 | GitHub | Slack | Linear | Notion | Cursor |

Jira and Confluence are written as friendly pack keys, then normalized to backend plugin IDs by `backend/demo_seed/realdata/connect.py`.

## Secrets Mapping

Create the local file:

```bash
cp backend/demo_seed/secrets.demo.example.yaml backend/demo_seed/secrets.demo.yaml
```

Each top-level `industries.<industry>` entry maps one industry pack to one platform org and its assigned plugins:

- `org_id`: platform organization ID for the demo tenant.
- `github`: `token`, `installation_id`, `org`, `webhook_secret`.
- `azure_devops`: `token`, `organization`, `project`, `webhook_secret`; set `auth_mode: bearer` only if the token is OAuth rather than PAT/basic.
- `slack`: `bot_token`, `team_id`, `team_name`, `signing_secret`, optional `config.notification_channel`.
- `jira`: `system_token`, `cloud_id`, `site_url`, optional `project_key`, `webhook_secret`.
- `linear`: `access_token`, `refresh_token`, `workspace_id`, `default_team_id`, `webhook_secret`.
- `confluence`: `system_token`, `cloud_id`, `site_url`, `space_key`, `webhook_secret`.
- `notion`: `access_token`, `workspace_id`, `default_parent_page_id`, `webhook_secret`.
- `cursor` or `claude_code`: `api_key`, `hook_secret`; optionally override `base_url` for the governance analyze endpoint.

Only fill the providers assigned to that industry. Leave unassigned providers absent or empty.

## Dry-Run Commands

From repo root:

```bash
make demo-all
make demo-verify
```

Equivalent direct commands:

```bash
python3 backend/demo_seed/orchestrate.py --all --dry-run --secrets-file backend/demo_seed/secrets.demo.example.yaml
python3 backend/demo_seed/verify.py --all --secrets-file backend/demo_seed/secrets.demo.example.yaml
python3 backend/demo_seed/orchestrate.py --industry fintech --dry-run --secrets-file backend/demo_seed/secrets.demo.example.yaml
```

Preview connection rows only:

```bash
python3 backend/demo_seed/realdata/connect.py --all --dry-run --secrets-file backend/demo_seed/secrets.demo.example.yaml
```

Preview a single provider push from `backend/` so package imports resolve cleanly:

```bash
cd backend
python3 -m demo_seed.realdata.github_push --industry fintech --dry-run --secrets-file demo_seed/secrets.demo.example.yaml
python3 -m demo_seed.realdata.slack_push --industry fintech --dry-run --secrets-file demo_seed/secrets.demo.example.yaml
```

## Real Run Commands

After `secrets.demo.yaml` is populated and the stack is running:

```bash
python3 backend/demo_seed/orchestrate.py --all --secrets-file backend/demo_seed/secrets.demo.yaml --token "$CT_AUTH_TOKEN"
```

Run one industry first when preparing a demo:

```bash
python3 backend/demo_seed/orchestrate.py --industry fintech --secrets-file backend/demo_seed/secrets.demo.yaml --token "$CT_AUTH_TOKEN" --fail-fast
```

Useful scoped variants:

```bash
python3 backend/demo_seed/orchestrate.py --industry ecommerce --secrets-file backend/demo_seed/secrets.demo.yaml --skip-verify
python3 backend/demo_seed/orchestrate.py --industry insurance --secrets-file backend/demo_seed/secrets.demo.yaml --skip-realdata
python3 backend/demo_seed/orchestrate.py --industry govpublic --secrets-file backend/demo_seed/secrets.demo.yaml --skip-brain
```

Provider-specific real pushes are available from `backend/`:

```bash
cd backend
python3 -m demo_seed.realdata.github_push --industry fintech --secrets-file demo_seed/secrets.demo.yaml
python3 -m demo_seed.realdata.azure_push --industry insurance --secrets-file demo_seed/secrets.demo.yaml
python3 -m demo_seed.realdata.slack_push --industry fintech --secrets-file demo_seed/secrets.demo.yaml
python3 -m demo_seed.realdata.jira_push --industry healthcare --secrets-file demo_seed/secrets.demo.yaml
python3 -m demo_seed.realdata.linear_push --industry ecommerce --secrets-file demo_seed/secrets.demo.yaml
python3 -m demo_seed.realdata.confluence_push --industry govpublic --secrets-file demo_seed/secrets.demo.yaml
python3 -m demo_seed.realdata.notion_push --industry saas --secrets-file demo_seed/secrets.demo.yaml
python3 -m demo_seed.realdata.ide_push --industry media --secrets-file demo_seed/secrets.demo.yaml
```

## Verification

Local/no-token verification checks pack contracts and reports remote API checks as skipped:

```bash
make demo-verify
python3 backend/demo_seed/verify.py --all --secrets-file backend/demo_seed/secrets.demo.example.yaml
```

Full verification requires a platform token:

```bash
python3 backend/demo_seed/verify.py --all --secrets-file backend/demo_seed/secrets.demo.yaml --token "$CT_AUTH_TOKEN"
python3 backend/demo_seed/verify.py --industry fintech --secrets-file backend/demo_seed/secrets.demo.yaml --token "$CT_AUTH_TOKEN" --fail-fast
```

If Brain is served on a different base URL:

```bash
python3 backend/demo_seed/verify.py --all --base-url http://localhost:8000 --brain-url http://localhost:8000 --token "$CT_AUTH_TOKEN" --secrets-file backend/demo_seed/secrets.demo.yaml
```

The harness checks Settings integrations, engineering metrics, governance policies/traces/analytics, compliance gaps, project analysis, PR/baseline runs, Brain changes/timeline/graph/readiness, and admin overview.

## Reset And Idempotency

- `orchestrate.py --reset` applies scoped reset behavior for seeders that support it. It is intended to reset only the selected demo org, not global provider state.
- Provider pushes use deterministic demo tags such as `ct-demo` idempotency markers where supported. GitHub repo metadata and Confluence pages are upsert-like; Slack, Jira, Linear, and Notion can create additional visible items on repeated real runs.
- Prefer a dry-run, then one real single-industry run, then `verify.py --industry ... --fail-fast`, then `--all`.
- For a clean provider presentation, manually archive/delete duplicated Slack channels/messages, Jira/Linear issues, Notion pages, or provider repos if a previous live run partially completed.
- Do not use destructive git or database resets outside the scoped demo tooling unless you have explicit approval.

## Troubleshooting

- `Secrets file not found`: copy the example file to `backend/demo_seed/secrets.demo.yaml` or pass `--secrets-file`.
- `no org id`: fill `industries.<industry>.org_id` or run with `--org-id` for a single industry.
- Provider 401/403: rotate or re-consent the external app token; confirm scopes and workspace/org installation.
- Slack `name_taken`: expected on rerun; the pusher posts to the existing channel when possible.
- Jira/Confluence site errors: verify `site_url`, `cloud_id`, project key, and Confluence `space_key`.
- Linear errors: verify `default_team_id` and that the API token can create issues.
- Notion parent errors: share the parent page with the integration and set `default_parent_page_id`.
- IDE traces fail: check the platform API base URL, auth token, and `/governance/policies/analyze` reachability.
- Verification skips remote checks: pass `--token` or set `DEMO_VERIFY_TOKEN` / `CT_AUTH_TOKEN`.
- Verification returns empty data: confirm Celery/backfill workers are running, wait for ingestion, then rerun `verify.py`.
- Brain pages are empty: confirm Brain services, Neo4j, Postgres-brain, and Brain seed steps completed for that org.

## Presenter Flow

1. Before the call, run `make demo-all`, then a real single-industry run for the anchor vertical, then `verify.py --industry <anchor> --token "$CT_AUTH_TOKEN" --fail-fast`.
2. Open the target org in the frontend and confirm Settings -> Integrations shows the assigned providers connected.
3. Start on Engineering Metrics to show activity, spend, developers/teams, PR lineage, and dashboard widgets.
4. Move to Governance to show policies, telemetry traces, policy violations, trust score, and risk heatmap.
5. Open Compliance Gaps to connect the industry narrative to audit/compliance evidence.
6. Open Projects / PR Analysis to show repo, PR, baseline, and run history.
7. Open Brain changes/review queue/readiness to show cross-system context and risk explanation.
8. Finish in the external provider workspace: repo/PR, Slack thread, ticket, docs page, and IDE trace source.

## Industry Storylines And Click Paths

### Fintech: ClosingDesk Inc.

Mortgage closing automation under SOC 2 pressure. Show healthy document verification work (`LOAN-1842`), borrower portal attention (`LOAN-2103`), SOC 2 remediation (`COMP-447`), and a costly/refactor attention path (`LOAN-2251`).

Click: Engineering Metrics -> developer/team detail -> Governance policy violations -> Compliance Gaps -> Project PR analysis for loan/document repos -> Brain change timeline/readiness -> Settings integrations -> GitHub, Slack, Jira, Confluence, Cursor evidence.

### Healthcare: CareBridge Health

HIPAA care-coordination demo with discharge automation (`HIP-128`), remote monitoring alert triage needing attention (`CARE-211`), and critical PHI/audit hardening (`SEC-044`).

Click: Compliance Gaps for HIPAA/PHI controls -> Governance traces from Claude Code -> Brain graph around PHI consent and clinical workflow repos -> Jira/Confluence evidence -> Slack care-team thread.

### Ecommerce: CartPilot Commerce

PCI marketplace story with tokenized checkout (`PAY-312`), fulfillment operations attention (`OPS-159`), and critical PCI evidence cleanup (`PCI-077`).

Click: Engineering Metrics for checkout/promo activity -> Compliance Gaps for PCI -> Governance blocked/card-data traces -> Linear ticket detail -> Notion evidence page -> GitHub repo/README branch -> Slack checkout thread.

### SaaS: NimbleOps Cloud

Enterprise SaaS and SOC 2 story with tenant isolation (`ENT-420`), retry observability attention (`REL-205`), and critical SOC 2 evidence automation (`SOC2-118`).

Click: Trust score/risk heatmap -> Projects for workflow runtime/admin console -> Brain readiness for tenant isolation -> Linear issues -> Notion audit evidence -> GitHub repos -> Slack enterprise escalation thread.

### Insurance: HarborShield Insurance

Claims and underwriting modernization with healthy claims intake (`CLM-502`), actuarial model explainability attention (`ACT-190`), and critical PII search remediation (`PII-063`).

Click: Azure DevOps repo/project evidence -> Governance PII policy violations -> Compliance Gaps -> Project analysis for claims/actuarial repos -> Jira privacy finding -> Confluence runbook -> Slack claims thread.

### Gov/Public: CivicFlow Public Services

FedRAMP citizen-services story with benefits case evidence (`FED-221`), permit SLA workflow attention (`PERM-118`), and critical ATO boundary control prep (`ATO-045`).

Click: Compliance Gaps for FedRAMP/ATO -> Brain review queue/readiness -> Governance traces from Claude Code -> Azure DevOps repos -> Jira assessor findings -> Confluence evidence -> Slack agency pilot thread.

### Manufacturing: ForgeLine Manufacturing

Industrial operations story with resilient factory telemetry (`IOT-330`), supplier-risk console attention (`SCM-144`), and critical OT network change controls (`OT-062`).

Click: Engineering Metrics by repo/team -> Governance controls for OT-facing changes -> Brain graph around factory gateway and quality APIs -> Azure DevOps repos -> Jira plant security ticket -> Confluence safety evidence -> Slack line-ops thread.

### Media: SignalWave Media

Media/telecom story with subscriber privacy preferences (`SUB-284`), live ad pacing attention (`ADS-130`), and critical broadcast failover readiness (`REL-061`).

Click: Metrics spend/PR lineage -> Compliance Gaps for privacy and reliability evidence -> Brain timeline/readiness for live-event failover -> Linear issues -> Notion readiness page -> GitHub repos -> Slack live-ops thread.

