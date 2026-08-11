#!/usr/bin/env bash
set -euo pipefail

# Seeds a focused demo for the two stakeholder questions:
# 1. "Who authored, reviewed/approved, and deployed this code?"
# 2. "Can we detect/flag changes that violate compliance or secure coding policy?"
#
# Safe to re-run. It removes only records whose IDs start with zz_demo_compliance_.

ORG_ID="${ORG_ID:-1}"
NEO4J_USER="${NEO4J_USER:-neo4j}"
NEO4J_PASSWORD="${NEO4J_PASSWORD:-brain-neo4j-please-change}"
PG_USER="${PGUSER:-ct_user}"
PG_DB="${PGDATABASE:-cognitivtrust}"

if ! docker ps >/dev/null 2>&1; then
  echo "Docker is not available. Start Docker Desktop and re-run this script." >&2
  exit 1
fi

echo "Seeding compliance/provenance demo data for org_id=${ORG_ID} ..."

# The heredocs below are single-quoted so the literal Cypher/SQL is never
# touched by the shell.  We use the placeholder __ORG_ID__ for the tenant id
# and substitute it with sed so the seed lands on the org under test (set
# ORG_ID=<n> before running).  Using sed instead of an unquoted heredoc avoids
# accidental expansion of any $-tokens inside JSON payloads.
cat <<'CYPHER' | sed "s/__ORG_ID__/${ORG_ID}/g" | docker exec -i neo4j-brain cypher-shell -u "${NEO4J_USER}" -p "${NEO4J_PASSWORD}"
MATCH (n)
WHERE n.id STARTS WITH 'zz_demo_compliance_'
   OR n.atom_id STARTS WITH 'zz_demo_compliance_'
DETACH DELETE n;

CREATE
  (custody:Atom:ChangeAtom {
    id: 'zz_demo_compliance_custody_9001',
    atom_id: 'zz_demo_compliance_custody_9001',
    org_id: __ORG_ID__,
    type: 'change',
    title: 'DEMO: Payment service change with full custody',
    status: 'deployed',
    origin: 'github',
    primary_owner: 'alex.engineer',
    repo_name: 'jimil-ct/brain-payment-api',
    pr_number: 9001,
    readiness_score: 96,
    readiness_band: 'ready',
    decision_count: 1,
    risk_count: 0,
    agent_action_count: 1,
    verification_count: 1,
    created_at: datetime('2026-06-05T08:30:00Z'),
    updated_at: datetime('2026-06-05T09:22:00Z'),
    payload: '{"title":"DEMO: Payment service change with full custody","status":"deployed","origin":"github","primary_owner":"alex.engineer","repo_name":"jimil-ct/brain-payment-api","repo":"jimil-ct/brain-payment-api","pr_number":9001,"branch":"feature/payment-custody-demo","head_sha":"abc9001","last_event_at":"2026-06-05T09:22:00Z","readiness_score":96,"readiness_band":"ready","decision_count":1,"risk_count":0,"agent_action_count":1,"verification_count":1}'
  }),
  (custodyDecision:Atom:DecisionAtom {
    id: 'zz_demo_compliance_decision_9001',
    atom_id: 'zz_demo_compliance_decision_9001',
    org_id: __ORG_ID__,
    type: 'decision',
    change_id: 'zz_demo_compliance_custody_9001',
    actor: 'alex.engineer',
    kind: 'pr_open',
    repo: 'jimil-ct/brain-payment-api',
    pr_number: 9001,
    verdict: 'approved',
    summary: 'PR #9001 opened by alex.engineer',
    created_at: datetime('2026-06-05T08:31:00Z'),
    payload: '{"title":"DEMO: Payment service change with full custody","summary":"Adds HMAC verification and audit logging for payment webhooks.","actor":"alex.engineer","kind":"pr_open","repo":"jimil-ct/brain-payment-api","pr_number":9001,"pr_url":"https://github.com/jimil-ct/brain-payment-api/pull/9001"}'
  }),
  (custodyReview:Atom:ReviewAtom {
    id: 'zz_demo_compliance_review_9001',
    atom_id: 'zz_demo_compliance_review_9001',
    org_id: __ORG_ID__,
    type: 'review',
    change_id: 'zz_demo_compliance_custody_9001',
    reviewer: 'ravi.security',
    verdict: 'approve',
    is_human: true,
    summary: 'Human review approved by ravi.security',
    created_at: datetime('2026-06-05T08:55:00Z'),
    payload: '{"reviewer":"ravi.security","verdict":"approve","summary":"Approved after checking HMAC verification, audit logging, and tenant scoping.","repo":"jimil-ct/brain-payment-api","pr_number":9001,"is_human":true}'
  }),
  (custodyVerify:Atom:VerificationAtom {
    id: 'zz_demo_compliance_verify_9001',
    atom_id: 'zz_demo_compliance_verify_9001',
    org_id: __ORG_ID__,
    type: 'verification',
    change_id: 'zz_demo_compliance_custody_9001',
    verdict: 'approve',
    score: 0.96,
    summary: 'Verification passed secure coding and custody checks',
    created_at: datetime('2026-06-05T09:00:00Z'),
    payload: '{"verdict":"approve","score":0.96,"reasons":[{"code":"secure_coding_pass","detail":"HMAC verification, audit logging, and org_id scoping are present."}],"explain_narrative":"The change satisfies secure coding and change-management evidence requirements."}'
  }),
  (custodyMerge:Atom:MergeAtom {
    id: 'zz_demo_compliance_merge_9001',
    atom_id: 'zz_demo_compliance_merge_9001',
    org_id: __ORG_ID__,
    type: 'merge',
    change_id: 'zz_demo_compliance_custody_9001',
    merged_by: 'mona.release',
    merge_commit_sha: 'abc9001merge',
    target_branch: 'main',
    summary: 'Merged to main by mona.release',
    created_at: datetime('2026-06-05T09:08:00Z'),
    payload: '{"merged_by":"mona.release","merge_commit_sha":"abc9001merge","target_branch":"main","repo":"jimil-ct/brain-payment-api","pr_number":9001}'
  }),
  (custodyDeploy:Atom {
    id: 'zz_demo_compliance_deploy_9001',
    atom_id: 'zz_demo_compliance_deploy_9001',
    org_id: __ORG_ID__,
    type: 'deploy',
    change_id: 'zz_demo_compliance_custody_9001',
    environment: 'production',
    state: 'success',
    actor: 'deploy-bot',
    commit_sha: 'abc9001merge',
    event_time: datetime('2026-06-05T09:22:00Z'),
    summary: 'Production deployment completed by deploy-bot',
    payload: '{"external_id":"deploy-9001","source":"github","environment":"production","state":"success","repo":"jimil-ct/brain-payment-api","commit_sha":"abc9001merge","actor":"deploy-bot","completed_at":"2026-06-05T09:22:00Z","target_url":"https://deploys.example.com/9001"}'
  }),
  (custodyPolicy:Atom:PolicyAtom {
    id: 'zz_demo_compliance_policy_secure_sdlc',
    atom_id: 'zz_demo_compliance_policy_secure_sdlc',
    org_id: __ORG_ID__,
    type: 'policy',
    name: 'Secure coding and change-management standard',
    version: 'demo-1',
    summary: 'Secure coding and change-management policy',
    created_at: datetime('2026-06-05T08:00:00Z'),
    payload: '{"title":"Secure coding and change-management standard","summary":"Requires tenant scoping, human approval, verification, and production deployment evidence.","enforcement":"warn","framework_ids":["SOC2-CC8.1","ISO27001-A.8.28"]}'
  }),
  (custodyProv:Atom:ProvenanceAtom {
    id: 'zz_demo_compliance_provenance_9001',
    atom_id: 'zz_demo_compliance_provenance_9001',
    org_id: __ORG_ID__,
    type: 'provenance',
    change_id: 'zz_demo_compliance_custody_9001',
    agent_id: 'cursor-agent',
    agent_kind: 'cursor',
    trigger: 'pr_event',
    trigger_ref: 'PR-9001',
    prompt_template_hash: 'demo-template-hash',
    prompt_template_version: 'demo-1',
    model_id: 'gpt-5.5',
    output_kind: 'code_edit',
    output_hash: 'demo-output-hash-9001',
    output_summary: 'Implemented payment webhook HMAC verification with audit logging.',
    summary: 'Cursor agent produced secure payment webhook changes',
    files_touched: ['services/payments/webhooks.py'],
    human_reviewer: 'ravi.security',
    human_verdict: 'approved',
    oversight_model: 'human_in_the_loop',
    outcome: 'merged',
    created_at: datetime('2026-06-05T08:40:00Z'),
    payload: '{}'
  }),
  (reviewer:PersonAtom {
    id: 'zz_demo_compliance_person_reviewer',
    atom_id: 'zz_demo_compliance_person_reviewer',
    org_id: __ORG_ID__,
    name: 'ravi.security',
    email: 'ravi.security@example.com'
  }),
  (violation:Atom:ChangeAtom {
    id: 'zz_demo_compliance_violation_9002',
    atom_id: 'zz_demo_compliance_violation_9002',
    org_id: __ORG_ID__,
    type: 'change',
    title: 'DEMO: Insecure tenant query blocked by policy',
    status: 'reviewing',
    origin: 'github',
    primary_owner: 'casey.agent',
    repo_name: 'jimil-ct/brain-payment-api',
    pr_number: 9002,
    readiness_score: 31,
    readiness_band: 'blocked',
    decision_count: 1,
    risk_count: 1,
    agent_action_count: 1,
    verification_count: 1,
    readiness_blocker: 'Secure coding violation: missing org_id tenant filter',
    created_at: datetime('2026-06-05T09:30:00Z'),
    updated_at: datetime('2026-06-05T09:45:00Z'),
    payload: '{"title":"DEMO: Insecure tenant query blocked by policy","status":"reviewing","origin":"github","primary_owner":"casey.agent","repo_name":"jimil-ct/brain-payment-api","repo":"jimil-ct/brain-payment-api","pr_number":9002,"branch":"feature/insecure-query-demo","head_sha":"def9002","last_event_at":"2026-06-05T09:45:00Z","readiness_score":31,"readiness_band":"blocked","readiness_blocker":"Secure coding violation: missing org_id tenant filter","readiness_missing_signals":["human_review","approval","deployment"],"decision_count":1,"risk_count":1,"agent_action_count":1,"verification_count":1}'
  }),
  (violationDecision:Atom:DecisionAtom {
    id: 'zz_demo_compliance_decision_9002',
    atom_id: 'zz_demo_compliance_decision_9002',
    org_id: __ORG_ID__,
    type: 'decision',
    change_id: 'zz_demo_compliance_violation_9002',
    actor: 'casey.agent',
    kind: 'pr_open',
    repo: 'jimil-ct/brain-payment-api',
    pr_number: 9002,
    verdict: 'needs_review',
    summary: 'PR #9002 opened by casey.agent',
    created_at: datetime('2026-06-05T09:31:00Z'),
    payload: '{"title":"DEMO: Insecure tenant query blocked by policy","summary":"Adds a payment query without org_id tenant scoping.","actor":"casey.agent","kind":"pr_open","repo":"jimil-ct/brain-payment-api","pr_number":9002,"pr_url":"https://github.com/jimil-ct/brain-payment-api/pull/9002"}'
  }),
  (violationVerify:Atom:VerificationAtom {
    id: 'zz_demo_compliance_verify_9002',
    atom_id: 'zz_demo_compliance_verify_9002',
    org_id: __ORG_ID__,
    type: 'verification',
    change_id: 'zz_demo_compliance_violation_9002',
    verdict: 'block',
    score: 0.18,
    reasons: ['missing_org_id_filter', 'missing_human_review'],
    summary: 'Verification blocked missing org_id tenant filter',
    created_at: datetime('2026-06-05T09:38:00Z'),
    payload: '{"verdict":"block","score":0.18,"reasons":[{"code":"missing_org_id_filter","detail":"Database query reads payment records without org_id tenant filter."},{"code":"missing_human_review","detail":"Sensitive payment change has no human reviewer/approver evidence."}],"explain_narrative":"The change violates secure coding and change-management policy and should not be deployed."}'
  }),
  (violationTrace:Atom:GovernanceTraceAtom {
    id: 'zz_demo_compliance_trace_9002',
    atom_id: 'zz_demo_compliance_trace_9002',
    org_id: __ORG_ID__,
    type: 'governance_trace',
    change_id: 'zz_demo_compliance_violation_9002',
    policy_id: 'zz_demo_compliance_policy_secure_sdlc',
    verdict: 'block',
    severity: 'high',
    actor: 'agent:cursor-agent',
    surface: 'ide_hook',
    summary: 'Secure coding violation: missing org_id tenant filter.',
    rationale: 'Multi-tenant payment query must include org_id filter before merge/deploy.',
    repo: 'jimil-ct/brain-payment-api',
    pr_number: 9002,
    score: 0.18,
    created_at: datetime('2026-06-05T09:39:00Z'),
    payload: '{"policy_id":"secure_coding_standard","verdict":"block","severity":"high","actor":"agent:cursor-agent","surface":"ide_hook","summary":"Secure coding violation: missing org_id tenant filter.","rationale":"Multi-tenant payment query must include org_id filter before merge/deploy.","repo":"jimil-ct/brain-payment-api","paths":["services/payments/repository.py"],"pr_number":9002,"score":0.18}'
  }),
  (violationProv:Atom:ProvenanceAtom {
    id: 'zz_demo_compliance_provenance_9002',
    atom_id: 'zz_demo_compliance_provenance_9002',
    org_id: __ORG_ID__,
    type: 'provenance',
    change_id: 'zz_demo_compliance_violation_9002',
    agent_id: 'cursor-agent',
    agent_kind: 'cursor',
    trigger: 'ide_hook',
    trigger_ref: 'PR-9002',
    prompt_template_hash: 'demo-template-hash',
    prompt_template_version: 'demo-1',
    model_id: 'gpt-5.5',
    output_kind: 'code_edit',
    output_hash: 'demo-output-hash-9002',
    output_summary: 'Generated payment query missing org_id tenant filter.',
    summary: 'Cursor agent generated payment query change',
    files_touched: ['services/payments/repository.py'],
    human_verdict: 'pending',
    oversight_model: 'human_in_the_loop',
    outcome: 'pending',
    created_at: datetime('2026-06-05T09:34:00Z'),
    payload: '{}'
  });

MATCH (custody:ChangeAtom {id:'zz_demo_compliance_custody_9001'})
MATCH (custodyDecision:DecisionAtom {id:'zz_demo_compliance_decision_9001'})
MATCH (custodyReview:ReviewAtom {id:'zz_demo_compliance_review_9001'})
MATCH (custodyVerify:VerificationAtom {id:'zz_demo_compliance_verify_9001'})
MATCH (custodyMerge:MergeAtom {id:'zz_demo_compliance_merge_9001'})
MATCH (custodyDeploy:Atom {id:'zz_demo_compliance_deploy_9001'})
MATCH (custodyPolicy:PolicyAtom {id:'zz_demo_compliance_policy_secure_sdlc'})
MATCH (custodyProv:ProvenanceAtom {id:'zz_demo_compliance_provenance_9001'})
MATCH (reviewer:PersonAtom {id:'zz_demo_compliance_person_reviewer'})
MERGE (custody)-[:HAS_DECISION {org_id:__ORG_ID__}]->(custodyDecision)
MERGE (custody)-[:HAS_REVIEW {org_id:__ORG_ID__}]->(custodyReview)
MERGE (custody)-[:HAS_VERIFICATION {org_id:__ORG_ID__}]->(custodyVerify)
MERGE (custodyMerge)-[:MERGED {org_id:__ORG_ID__}]->(custody)
MERGE (custodyDeploy)-[:DEPLOYS_CHANGE {org_id:__ORG_ID__}]->(custody)
MERGE (custodyProv)-[:PRODUCED_OUTPUT {org_id:__ORG_ID__}]->(custody)
MERGE (custodyProv)-[:APPLIED_POLICY {org_id:__ORG_ID__}]->(custodyPolicy)
MERGE (custodyProv)-[:REVIEWED_BY_HUMAN {org_id:__ORG_ID__}]->(reviewer);

MATCH (violation:ChangeAtom {id:'zz_demo_compliance_violation_9002'})
MATCH (violationDecision:DecisionAtom {id:'zz_demo_compliance_decision_9002'})
MATCH (violationVerify:VerificationAtom {id:'zz_demo_compliance_verify_9002'})
MATCH (violationTrace:GovernanceTraceAtom {id:'zz_demo_compliance_trace_9002'})
MATCH (custodyPolicy:PolicyAtom {id:'zz_demo_compliance_policy_secure_sdlc'})
MATCH (violationProv:ProvenanceAtom {id:'zz_demo_compliance_provenance_9002'})
MERGE (violation)-[:HAS_DECISION {org_id:__ORG_ID__}]->(violationDecision)
MERGE (violation)-[:HAS_VERIFICATION {org_id:__ORG_ID__}]->(violationVerify)
MERGE (violation)-[:HAS_PLAN_CHECK {org_id:__ORG_ID__}]->(violationTrace)
MERGE (violationProv)-[:PRODUCED_OUTPUT {org_id:__ORG_ID__}]->(violation)
MERGE (violationProv)-[:APPLIED_POLICY {org_id:__ORG_ID__}]->(custodyPolicy);

// ---------------------------------------------------------------------------
// Agent attribution (PRODUCED_BY_AGENT -> AgentAtom) so the controls that
// key off the producing agent light up (SOC2 CC7.2, ISO A.5.3 / A.8.32,
// EU Art.14 human oversight).
// ---------------------------------------------------------------------------
CREATE (agent1:Atom:AgentAtom {
  id: 'zz_demo_compliance_agent_9001',
  atom_id: 'zz_demo_compliance_agent_9001',
  org_id: __ORG_ID__,
  type: 'agent',
  agent_id: 'cursor-agent',
  agent_kind: 'cursor',
  created_at: datetime('2026-06-05T08:40:00Z')
});
CREATE (agent2:Atom:AgentAtom {
  id: 'zz_demo_compliance_agent_9002',
  atom_id: 'zz_demo_compliance_agent_9002',
  org_id: __ORG_ID__,
  type: 'agent',
  agent_id: 'cursor-agent',
  agent_kind: 'cursor',
  created_at: datetime('2026-06-05T09:34:00Z')
});
MATCH (c:ChangeAtom {id:'zz_demo_compliance_custody_9001'}), (a:AgentAtom {id:'zz_demo_compliance_agent_9001'})
MERGE (c)-[:PRODUCED_BY_AGENT {org_id:__ORG_ID__}]->(a);
MATCH (c:ChangeAtom {id:'zz_demo_compliance_violation_9002'}), (a:AgentAtom {id:'zz_demo_compliance_agent_9002'})
MERGE (c)-[:PRODUCED_BY_AGENT {org_id:__ORG_ID__}]->(a);

// ---------------------------------------------------------------------------
// Tamper-evident audit log (AuditLogEntry) so the access/auth/log-integrity
// controls compute (SOC2 CC6.1 / CC6.2, EU Art.12.2 log integrity).
// ---------------------------------------------------------------------------
CREATE (audit1:AuditLogEntry {
  id: 'zz_demo_compliance_audit_ingest_9001',
  org_id: __ORG_ID__,
  surface: 'ingest',
  actor: 'cursor-agent',
  request_id: 'req-ingest-9001',
  payload_hash: 'sha256:auditpayload9001',
  chain_hash: 'sha256:chain9001',
  prev_hash: 'sha256:chain9000',
  signature: 'sig:audit9001',
  created_at: datetime('2026-06-05T08:42:00Z')
});
CREATE (audit2:AuditLogEntry {
  id: 'zz_demo_compliance_audit_verify_9001',
  org_id: __ORG_ID__,
  surface: 'verify',
  actor: 'security-lead@company.com',
  request_id: 'req-verify-9001',
  payload_hash: 'sha256:auditpayload9001v',
  chain_hash: 'sha256:chain9002',
  prev_hash: 'sha256:chain9001',
  signature: 'sig:audit9001v',
  created_at: datetime('2026-06-05T09:06:00Z')
});
CREATE (audit3:AuditLogEntry {
  id: 'zz_demo_compliance_audit_auth_admin',
  org_id: __ORG_ID__,
  surface: 'auth',
  actor: 'security-lead@company.com',
  request_id: 'req-auth-admin',
  payload_hash: 'sha256:auditauth',
  chain_hash: 'sha256:chain9003',
  prev_hash: 'sha256:chain9002',
  signature: 'sig:auditauth',
  created_at: datetime('2026-06-05T08:35:00Z')
});
CREATE (audit4:AuditLogEntry {
  id: 'zz_demo_compliance_audit_agent_action',
  org_id: __ORG_ID__,
  surface: 'agent_action',
  actor: 'cursor-agent',
  request_id: 'req-agent-9002',
  payload_hash: 'sha256:auditagent',
  chain_hash: 'sha256:chain9004',
  prev_hash: 'sha256:chain9003',
  signature: 'sig:auditagent',
  created_at: datetime('2026-06-05T09:35:00Z')
});
CYPHER

cat <<'SQL' | sed "s/__ORG_ID__/${ORG_ID}/g" | docker exec -i postgres psql -U "${PG_USER}" -d "${PG_DB}"
DELETE FROM verification_advisories WHERE change_id LIKE 'zz_demo_compliance_%';
DELETE FROM agent_traces WHERE commit_sha IN ('abc9001merge', 'def9002');

INSERT INTO verification_advisories (
  org_id, change_id, agent_id, score, verdict, reasons, posted_status,
  chain_hash, blocking_enabled_at_post, block_threshold_at_post, created_at
) VALUES
  (
    __ORG_ID__,
    'zz_demo_compliance_custody_9001',
    'cursor-agent',
    96,
    'pass',
    '[{"code":"secure_coding_pass","detail":"Author, reviewer, approver, merge, and production deploy evidence are present."}]'::json,
    'success',
    'demo-chain-custody-9001',
    true,
    70,
    now()
  ),
  (
    __ORG_ID__,
    'zz_demo_compliance_violation_9002',
    'cursor-agent',
    18,
    'block',
    '[{"code":"missing_org_id_filter","detail":"Payment query lacks org_id tenant filter."},{"code":"missing_review","detail":"No human reviewer/approver evidence recorded."}]'::json,
    'failure',
    'demo-chain-violation-9002',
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
    'afterFileEdit',
    'cursor-agent',
    'cursor',
    'jimil-ct/brain-payment-api',
    'feature/payment-custody-demo',
    'abc9001merge',
    'alex.engineer@example.com',
    '{"file_path":"services/payments/webhooks.py"}'::json,
    'allow',
    'Secure coding standard satisfied',
    now()
  ),
  (
    __ORG_ID__,
    'afterFileEdit',
    'cursor-agent',
    'cursor',
    'jimil-ct/brain-payment-api',
    'feature/insecure-query-demo',
    'def9002',
    'casey.agent@example.com',
    '{"file_path":"services/payments/repository.py"}'::json,
    'block',
    'Secure coding violation: missing org_id tenant filter',
    now()
  );
SQL

echo "Seeded compliance/provenance demo data:"
echo "  - zz_demo_compliance_custody_9001: full author/reviewer/approver/deployer custody"
echo "  - zz_demo_compliance_violation_9002: secure coding violation flagged/blocked"
