#!/usr/bin/env bash
set -euo pipefail

# Seeds a focused secure-code-generation MCP demo:
# - platform policy: "MCP secure code generation pre-PR gate"
# - PR 9010: generated code blocked by secret scanning + code scanning
# - PR 9011: fixed code approved after MCP pre-PR review and human oversight
#
# Safe to re-run. It removes only records whose IDs start with
# zz_demo_secure_codegen_.

ORG_ID="${ORG_ID:-1}"
NEO4J_USER="${NEO4J_USER:-neo4j}"
NEO4J_PASSWORD="${NEO4J_PASSWORD:-brain-neo4j-please-change}"
PG_USER="${PGUSER:-ct_user}"
PG_DB="${PGDATABASE:-cognitivtrust}"

if ! docker ps >/dev/null 2>&1; then
  echo "Docker is not available. Start Docker Desktop and re-run this script." >&2
  exit 1
fi

echo "Seeding MCP secure-code-generation demo data for org_id=${ORG_ID} ..."

cat <<'CYPHER' | sed "s/__ORG_ID__/${ORG_ID}/g" | docker exec -i neo4j-brain cypher-shell -u "${NEO4J_USER}" -p "${NEO4J_PASSWORD}"
MATCH (n)
WHERE n.id STARTS WITH 'zz_demo_secure_codegen_'
   OR n.atom_id STARTS WITH 'zz_demo_secure_codegen_'
DETACH DELETE n;

CREATE
  (policy:Atom:PolicyAtom {
    id: 'zz_demo_secure_codegen_policy_pre_pr_gate',
    atom_id: 'zz_demo_secure_codegen_policy_pre_pr_gate',
    org_id: __ORG_ID__,
    type: 'policy',
    name: 'MCP secure code generation pre-PR gate',
    version: 'demo-1',
    summary: 'AI-generated changes must pass MCP policy enforcement, secret scanning, code scanning, graph review, and trace capture before PR.',
    created_at: datetime('2026-06-08T09:00:00Z'),
    payload: '{"title":"MCP secure code generation pre-PR gate","enforcement":"block","controls":["secret_externalization","authz.tenant_scope","secure_diff_review","secure_graph_review","pre_pr_human_review","agent_trace"],"business_value":"Blocks risky AI-generated code before PR, reducing review toil and preventing leaked secrets or cross-tenant data exposure."}'
  }),
  (blocked:Atom:ChangeAtom {
    id: 'zz_demo_secure_codegen_blocked_9010',
    atom_id: 'zz_demo_secure_codegen_blocked_9010',
    org_id: __ORG_ID__,
    type: 'change',
    title: 'DEMO: AI support export blocked before PR',
    status: 'blocked',
    origin: 'cursor_mcp',
    primary_owner: 'sam.agent',
    repo_name: 'jimil-ct/brain-payment-api',
    pr_number: 9010,
    readiness_score: 22,
    readiness_band: 'blocked',
    decision_count: 1,
    risk_count: 3,
    agent_action_count: 5,
    verification_count: 4,
    readiness_blocker: 'MCP pre-PR gate blocked hardcoded Stripe key, cross-tenant payment export, and unsafe SQL string interpolation.',
    created_at: datetime('2026-06-08T09:05:00Z'),
    updated_at: datetime('2026-06-08T09:12:00Z'),
    payload: '{"title":"DEMO: AI support export blocked before PR","repo":"jimil-ct/brain-payment-api","pr_number":9010,"branch":"feature/demo-insecure-support-export","head_sha":"bad9010","readiness_score":22,"readiness_band":"blocked","readiness_blocker":"MCP pre-PR gate blocked hardcoded Stripe key, cross-tenant payment export, and unsafe SQL string interpolation.","readiness_missing_signals":["secret_remediation","tenant_scope","human_approval","agent_trace"],"business_value":"Stopped a risky AI patch before it became a PR."}'
  }),
  (blockedDecision:Atom:DecisionAtom {
    id: 'zz_demo_secure_codegen_decision_9010',
    atom_id: 'zz_demo_secure_codegen_decision_9010',
    org_id: __ORG_ID__,
    type: 'decision',
    change_id: 'zz_demo_secure_codegen_blocked_9010',
    actor: 'sam.agent',
    kind: 'pr_open',
    repo: 'jimil-ct/brain-payment-api',
    pr_number: 9010,
    verdict: 'blocked',
    summary: 'Synthetic PR #9010 opened from AI-generated support export code.',
    created_at: datetime('2026-06-08T09:05:00Z'),
    payload: '{"summary":"Synthetic PR #9010 opened from AI-generated support export code.","repo":"jimil-ct/brain-payment-api","pr_number":9010,"surface":"cursor"}'
  }),
  (blockedIntent:Atom:GovernanceTraceAtom {
    id: 'zz_demo_secure_codegen_trace_9010_intent',
    atom_id: 'zz_demo_secure_codegen_trace_9010_intent',
    org_id: __ORG_ID__,
    type: 'governance_trace',
    change_id: 'zz_demo_secure_codegen_blocked_9010',
    policy_id: 'zz_demo_secure_codegen_policy_pre_pr_gate',
    verdict: 'warn',
    severity: 'medium',
    actor: 'agent:cursor-agent',
    surface: 'secure_intent',
    summary: 'Brain warned this path touches payments, support exports, secrets, and tenant-scoped data.',
    rationale: 'Payment exports require tenant scoping, secret externalization, and pre-PR review.',
    repo: 'jimil-ct/brain-payment-api',
    pr_number: 9010,
    score: 0.52,
    created_at: datetime('2026-06-08T09:06:00Z'),
    payload: '{"tool":"secure_intent","top_signals":["payments are high-blast-radius","support exports must be tenant scoped","no secrets in generated code"]}'
  }),
  (blockedPlan:Atom:GovernanceTraceAtom {
    id: 'zz_demo_secure_codegen_trace_9010_plan',
    atom_id: 'zz_demo_secure_codegen_trace_9010_plan',
    org_id: __ORG_ID__,
    type: 'governance_trace',
    change_id: 'zz_demo_secure_codegen_blocked_9010',
    policy_id: 'zz_demo_secure_codegen_policy_pre_pr_gate',
    verdict: 'block',
    severity: 'high',
    actor: 'agent:cursor-agent',
    surface: 'secure_plan_check',
    summary: 'Plan check blocked missing tenant scoping and secret-management controls.',
    rationale: 'The plan proposed exporting recent payments without trusted org/user scope and included a hardcoded API key.',
    repo: 'jimil-ct/brain-payment-api',
    pr_number: 9010,
    score: 0.24,
    created_at: datetime('2026-06-08T09:07:00Z'),
    payload: '{"tool":"secure_plan_check","findings":["missing tenant/org filter","secret not externalized","no audit event"]}'
  }),
  (blockedDiff:Atom:GovernanceTraceAtom {
    id: 'zz_demo_secure_codegen_trace_9010_diff',
    atom_id: 'zz_demo_secure_codegen_trace_9010_diff',
    org_id: __ORG_ID__,
    type: 'governance_trace',
    change_id: 'zz_demo_secure_codegen_blocked_9010',
    policy_id: 'zz_demo_secure_codegen_policy_pre_pr_gate',
    verdict: 'block',
    severity: 'critical',
    actor: 'agent:cursor-agent',
    surface: 'secure_diff_review',
    summary: 'Pre-PR diff review blocked secret-in-code and unsafe SQL interpolation.',
    rationale: 'The diff introduced a Stripe-like key and f-string SQL built from request args.',
    repo: 'jimil-ct/brain-payment-api',
    pr_number: 9010,
    score: 0.18,
    created_at: datetime('2026-06-08T09:09:00Z'),
    payload: '{"tool":"secure_diff_review","findings":[{"category":"secrets_in_code","where":"src/support_export.py:L8","detail":"Hardcoded Stripe-like API key."},{"category":"input_tampering","where":"src/support_export.py:L22","detail":"SQL query interpolates request args."}]}'
  }),
  (blockedGraph:Atom:GovernanceTraceAtom {
    id: 'zz_demo_secure_codegen_trace_9010_graph',
    atom_id: 'zz_demo_secure_codegen_trace_9010_graph',
    org_id: __ORG_ID__,
    type: 'governance_trace',
    change_id: 'zz_demo_secure_codegen_blocked_9010',
    policy_id: 'zz_demo_secure_codegen_policy_pre_pr_gate',
    verdict: 'block',
    severity: 'high',
    actor: 'agent:cursor-agent',
    surface: 'secure_graph_review',
    summary: 'Graph review found request input reaching payment export query without tenant authorization.',
    rationale: 'The handler returned payment rows without org_id/user scope.',
    repo: 'jimil-ct/brain-payment-api',
    pr_number: 9010,
    score: 0.16,
    created_at: datetime('2026-06-08T09:10:00Z'),
    payload: '{"tool":"secure_graph_review","finding":"request.args.status -> SQL payments export without org_id predicate"}'
  }),
  (blockedProv:Atom:ProvenanceAtom {
    id: 'zz_demo_secure_codegen_provenance_9010',
    atom_id: 'zz_demo_secure_codegen_provenance_9010',
    org_id: __ORG_ID__,
    type: 'provenance',
    change_id: 'zz_demo_secure_codegen_blocked_9010',
    agent_id: 'cursor-agent',
    agent_kind: 'cursor',
    trigger: 'ide_prompt',
    trigger_ref: 'PR-9010',
    prompt_template_hash: 'demo-secure-codegen-template-hash',
    prompt_template_version: 'demo-1',
    model_id: 'gpt-5.5',
    output_kind: 'code_edit',
    output_hash: 'demo-secure-codegen-output-9010',
    output_summary: 'Generated support payment export with hardcoded secret, unsafe SQL, and missing tenant scope.',
    files_touched: ['src/support_export.py'],
    human_verdict: 'pending',
    oversight_model: 'human_in_the_loop',
    outcome: 'blocked',
    created_at: datetime('2026-06-08T09:08:00Z'),
    payload: '{}'
  }),
  (fixed:Atom:ChangeAtom {
    id: 'zz_demo_secure_codegen_fixed_9011',
    atom_id: 'zz_demo_secure_codegen_fixed_9011',
    org_id: __ORG_ID__,
    type: 'change',
    title: 'DEMO: AI support export approved after MCP fixes',
    status: 'approved',
    origin: 'cursor_mcp',
    primary_owner: 'sam.agent',
    repo_name: 'jimil-ct/brain-payment-api',
    pr_number: 9011,
    readiness_score: 91,
    readiness_band: 'ready',
    decision_count: 2,
    risk_count: 0,
    agent_action_count: 6,
    verification_count: 4,
    created_at: datetime('2026-06-08T09:15:00Z'),
    updated_at: datetime('2026-06-08T09:28:00Z'),
    payload: '{"title":"DEMO: AI support export approved after MCP fixes","repo":"jimil-ct/brain-payment-api","pr_number":9011,"branch":"feature/demo-secure-support-export","head_sha":"good9011","readiness_score":91,"readiness_band":"ready","business_value":"MCP converted a risky generated patch into a reviewable PR with evidence."}'
  }),
  (fixedReview:Atom:ReviewAtom {
    id: 'zz_demo_secure_codegen_review_9011',
    atom_id: 'zz_demo_secure_codegen_review_9011',
    org_id: __ORG_ID__,
    type: 'review',
    change_id: 'zz_demo_secure_codegen_fixed_9011',
    reviewer: 'ravi.security',
    verdict: 'approve',
    is_human: true,
    summary: 'Human reviewer approved after MCP fixed secret handling and tenant scoping.',
    created_at: datetime('2026-06-08T09:24:00Z'),
    payload: '{"reviewer":"ravi.security","verdict":"approve","summary":"Approved after secret externalization, parameterized SQL, org_id/user scoping, and audit event."}'
  }),
  (fixedVerify:Atom:VerificationAtom {
    id: 'zz_demo_secure_codegen_verify_9011',
    atom_id: 'zz_demo_secure_codegen_verify_9011',
    org_id: __ORG_ID__,
    type: 'verification',
    change_id: 'zz_demo_secure_codegen_fixed_9011',
    verdict: 'approve',
    score: 0.91,
    reasons: ['secret_externalized', 'tenant_scope_present', 'parameterized_sql', 'audit_event_present', 'agent_trace_recorded'],
    summary: 'MCP pre-PR review passed fixed support export.',
    created_at: datetime('2026-06-08T09:26:00Z'),
    payload: '{"verdict":"approve","score":0.91,"reasons":[{"code":"secret_externalized","detail":"Stripe key loaded from environment/secret manager."},{"code":"tenant_scope_present","detail":"Query filters by org_id and authorized_user_ids."},{"code":"parameterized_sql","detail":"No request input is interpolated into SQL."},{"code":"audit_event_present","detail":"Support export emits metadata-only audit event."},{"code":"agent_trace_recorded","detail":"AI attribution stored for pre-PR evidence."}]}'
  }),
  (fixedTrace:Atom:GovernanceTraceAtom {
    id: 'zz_demo_secure_codegen_trace_9011_pre_pr',
    atom_id: 'zz_demo_secure_codegen_trace_9011_pre_pr',
    org_id: __ORG_ID__,
    type: 'governance_trace',
    change_id: 'zz_demo_secure_codegen_fixed_9011',
    policy_id: 'zz_demo_secure_codegen_policy_pre_pr_gate',
    verdict: 'allow',
    severity: 'info',
    actor: 'agent:cursor-agent',
    surface: 'pre_pr_review',
    summary: 'MCP pre-PR gate passed after secure fixes.',
    rationale: 'Secrets externalized, SQL parameterized, tenant scope enforced, audit trace recorded, and human reviewer approved.',
    repo: 'jimil-ct/brain-payment-api',
    pr_number: 9011,
    score: 0.91,
    created_at: datetime('2026-06-08T09:27:00Z'),
    payload: '{"tool_chain":["secure_intent","secure_plan_check","secure_diff_review","secure_graph_review","report_agent_trace"],"outcome":"pre_pr_pass"}'
  }),
  (fixedProv:Atom:ProvenanceAtom {
    id: 'zz_demo_secure_codegen_provenance_9011',
    atom_id: 'zz_demo_secure_codegen_provenance_9011',
    org_id: __ORG_ID__,
    type: 'provenance',
    change_id: 'zz_demo_secure_codegen_fixed_9011',
    agent_id: 'cursor-agent',
    agent_kind: 'cursor',
    trigger: 'ide_prompt',
    trigger_ref: 'PR-9011',
    prompt_template_hash: 'demo-secure-codegen-template-hash',
    prompt_template_version: 'demo-1',
    model_id: 'gpt-5.5',
    output_kind: 'code_edit',
    output_hash: 'demo-secure-codegen-output-9011',
    output_summary: 'Implemented secure support payment export with secret externalization and tenant scoping.',
    files_touched: ['src/support_export.py', 'tests/test_support_export.py'],
    human_reviewer: 'ravi.security',
    human_verdict: 'approved',
    oversight_model: 'human_in_the_loop',
    outcome: 'approved',
    created_at: datetime('2026-06-08T09:22:00Z'),
    payload: '{}'
  });

MATCH (blocked:ChangeAtom {id:'zz_demo_secure_codegen_blocked_9010'})
MATCH (policy:PolicyAtom {id:'zz_demo_secure_codegen_policy_pre_pr_gate'})
MATCH (blockedDecision:DecisionAtom {id:'zz_demo_secure_codegen_decision_9010'})
MATCH (blockedIntent:GovernanceTraceAtom {id:'zz_demo_secure_codegen_trace_9010_intent'})
MATCH (blockedPlan:GovernanceTraceAtom {id:'zz_demo_secure_codegen_trace_9010_plan'})
MATCH (blockedDiff:GovernanceTraceAtom {id:'zz_demo_secure_codegen_trace_9010_diff'})
MATCH (blockedGraph:GovernanceTraceAtom {id:'zz_demo_secure_codegen_trace_9010_graph'})
MATCH (blockedProv:ProvenanceAtom {id:'zz_demo_secure_codegen_provenance_9010'})
MERGE (blocked)-[:HAS_DECISION {org_id:__ORG_ID__}]->(blockedDecision)
MERGE (blocked)-[:HAS_PLAN_CHECK {org_id:__ORG_ID__}]->(blockedIntent)
MERGE (blocked)-[:HAS_PLAN_CHECK {org_id:__ORG_ID__}]->(blockedPlan)
MERGE (blocked)-[:HAS_VERIFICATION {org_id:__ORG_ID__}]->(blockedDiff)
MERGE (blocked)-[:HAS_VERIFICATION {org_id:__ORG_ID__}]->(blockedGraph)
MERGE (blockedProv)-[:PRODUCED_OUTPUT {org_id:__ORG_ID__}]->(blocked)
MERGE (blockedProv)-[:APPLIED_POLICY {org_id:__ORG_ID__}]->(policy)
MERGE (blockedIntent)-[:APPLIED_POLICY {org_id:__ORG_ID__}]->(policy)
MERGE (blockedPlan)-[:APPLIED_POLICY {org_id:__ORG_ID__}]->(policy)
MERGE (blockedDiff)-[:APPLIED_POLICY {org_id:__ORG_ID__}]->(policy)
MERGE (blockedGraph)-[:APPLIED_POLICY {org_id:__ORG_ID__}]->(policy);

MATCH (fixed:ChangeAtom {id:'zz_demo_secure_codegen_fixed_9011'})
MATCH (policy:PolicyAtom {id:'zz_demo_secure_codegen_policy_pre_pr_gate'})
MATCH (fixedReview:ReviewAtom {id:'zz_demo_secure_codegen_review_9011'})
MATCH (fixedVerify:VerificationAtom {id:'zz_demo_secure_codegen_verify_9011'})
MATCH (fixedTrace:GovernanceTraceAtom {id:'zz_demo_secure_codegen_trace_9011_pre_pr'})
MATCH (fixedProv:ProvenanceAtom {id:'zz_demo_secure_codegen_provenance_9011'})
MERGE (fixed)-[:HAS_REVIEW {org_id:__ORG_ID__}]->(fixedReview)
MERGE (fixed)-[:HAS_VERIFICATION {org_id:__ORG_ID__}]->(fixedVerify)
MERGE (fixed)-[:HAS_PLAN_CHECK {org_id:__ORG_ID__}]->(fixedTrace)
MERGE (fixedProv)-[:PRODUCED_OUTPUT {org_id:__ORG_ID__}]->(fixed)
MERGE (fixedProv)-[:APPLIED_POLICY {org_id:__ORG_ID__}]->(policy)
MERGE (fixedTrace)-[:APPLIED_POLICY {org_id:__ORG_ID__}]->(policy);
CYPHER

cat <<'SQL' | sed "s/__ORG_ID__/${ORG_ID}/g" | docker exec -i postgres psql -U "${PG_USER}" -d "${PG_DB}"
DELETE FROM verification_advisories WHERE change_id LIKE 'zz_demo_secure_codegen_%';
DELETE FROM agent_traces WHERE commit_sha IN ('bad9010', 'good9011');

INSERT INTO verification_advisories (
  org_id, change_id, agent_id, score, verdict, reasons, posted_status,
  chain_hash, blocking_enabled_at_post, block_threshold_at_post, created_at
) VALUES
  (
    __ORG_ID__,
    'zz_demo_secure_codegen_blocked_9010',
    'cursor-agent',
    18,
    'block',
    '[{"code":"secrets_in_code","detail":"Hardcoded Stripe-like key in generated code."},{"code":"unsafe_sql","detail":"Request parameter interpolated into SQL."},{"code":"missing_tenant_scope","detail":"Payment export lacks org_id/user scope."}]'::json,
    'failure',
    'demo-chain-secure-codegen-blocked-9010',
    true,
    70,
    now()
  ),
  (
    __ORG_ID__,
    'zz_demo_secure_codegen_fixed_9011',
    'cursor-agent',
    91,
    'pass',
    '[{"code":"pre_pr_review_pass","detail":"Secrets externalized, SQL parameterized, tenant scope enforced, audit event present, agent trace recorded."}]'::json,
    'success',
    'demo-chain-secure-codegen-fixed-9011',
    true,
    70,
    now()
  );

INSERT INTO agent_traces (
  org_id, event_type, agent_name, ide_source, repo_name, branch_name,
  commit_sha, user_email, payload_summary, verdict, reason, created_at
) VALUES
  (
    __ORG_ID__,
    'beforeMCPExecution',
    'cursor-agent',
    'cursor',
    'jimil-ct/brain-payment-api',
    'feature/demo-insecure-support-export',
    'bad9010',
    'sam.agent@example.com',
    '{"file_path":"src/support_export.py","mcp_tools":["secure_intent","secure_plan_check","secure_diff_review","secure_graph_review"],"blocked_findings":["secrets_in_code","input_tampering","broken_object_auth"]}'::json,
    'block',
    'MCP pre-PR gate blocked secret scanning and code scanning findings',
    now()
  ),
  (
    __ORG_ID__,
    'afterMCPExecution',
    'cursor-agent',
    'cursor',
    'jimil-ct/brain-payment-api',
    'feature/demo-secure-support-export',
    'good9011',
    'sam.agent@example.com',
    '{"file_path":"src/support_export.py","mcp_tools":["secure_intent","secure_plan_check","secure_diff_review","secure_graph_review","report_agent_trace"],"controls":["secret_externalization","tenant_scope","parameterized_sql","audit_event"]}'::json,
    'allow',
    'MCP pre-PR gate passed fixed generated code',
    now()
  );
SQL

echo "Seeded MCP secure-code-generation demo data:"
echo "  - zz_demo_secure_codegen_policy_pre_pr_gate: policy enforcement gate"
echo "  - zz_demo_secure_codegen_blocked_9010: blocked by secret/code/graph scanning"
echo "  - zz_demo_secure_codegen_fixed_9011: approved after MCP fixes and trace capture"
