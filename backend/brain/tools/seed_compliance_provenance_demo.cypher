// Compliance + provenance stakeholder demo seed.
//
// Creates two org_id=1 changes:
//  1. A complete chain-of-custody change with author, approver, merge, deploy,
//     active policy evidence, provenance, and audit-ready receipt support.
//  2. A secure-coding violation change that is flagged by verification and
//     governance policy evidence.
//
// Safe to re-run.

MATCH (n)
WHERE n.id STARTS WITH 'zz_demo_compliance_'
   OR n.atom_id STARTS WITH 'zz_demo_compliance_'
DETACH DELETE n;

// ---------------------------------------------------------------------------
// Policies
// ---------------------------------------------------------------------------
CREATE (polReview:Atom:PolicyAtom {
  id: 'zz_demo_compliance_policy_review',
  atom_id: 'zz_demo_compliance_policy_review',
  org_id: 1,
  type: 'policy',
  name: 'Human review required for production AI changes',
  version: '2026.06',
  title: 'Human review required for production AI changes',
  created_at: datetime('2026-06-05T08:45:00Z'),
  payload: '{"title":"Human review required for production AI changes","enforcement":"block","framework_ids":["SOC2-CC8.1","ISO27001-A.8.25"],"scope_path_glob":["backend/**","deploy/**"]}'
});

CREATE (polSecure:Atom:PolicyAtom {
  id: 'zz_demo_compliance_policy_secure_coding',
  atom_id: 'zz_demo_compliance_policy_secure_coding',
  org_id: 1,
  type: 'policy',
  name: 'Secure coding standard: tenant isolation and safe SQL',
  version: '2026.06',
  title: 'Secure coding standard: tenant isolation and safe SQL',
  created_at: datetime('2026-06-05T08:45:00Z'),
  payload: '{"title":"Secure coding standard: tenant isolation and safe SQL","enforcement":"warn","framework_ids":["ISO27001-A.8.28","SOC2-CC5.2"],"scope_path_glob":["backend/services/**"]}'
});

// ---------------------------------------------------------------------------
// Change 1: complete evidence chain
// ---------------------------------------------------------------------------
CREATE (c1:Atom:ChangeAtom {
  id: 'zz_demo_compliance_custody_pr_9001',
  atom_id: 'zz_demo_compliance_custody_pr_9001',
  org_id: 1,
  type: 'change',
  title: 'feat: production-ready payment webhook hardening',
  summary: 'Payment webhook hardening with HMAC verification, human approval, merge, and production deploy evidence.',
  status: 'deployed',
  primary_owner: 'jimil-ct',
  repo: 'jimil-ct/brain-payment-api',
  repo_name: 'jimil-ct/brain-payment-api',
  pr_number: 9001,
  pr_url: 'https://github.com/jimil-ct/brain-payment-api/pull/9001',
  readiness_score: 96,
  readiness_band: 'ready',
  decision_count: 1,
  risk_count: 0,
  agent_action_count: 1,
  verification_count: 1,
  created_at: datetime('2026-06-05T08:45:00Z'),
  event_time: datetime('2026-06-05T08:45:00Z'),
  payload: '{"title":"feat: production-ready payment webhook hardening","status":"deployed","origin":"github_pr","primary_owner":"jimil-ct","repo_name":"jimil-ct/brain-payment-api","pr_number":9001,"pr_url":"https://github.com/jimil-ct/brain-payment-api/pull/9001","last_event_at":"2026-06-05T09:30:00Z","readiness_score":96,"readiness_band":"ready","decision_count":1,"risk_count":0,"agent_action_count":1,"verification_count":1}'
});

CREATE (dec1:Atom:DecisionAtom {
  id: 'zz_demo_compliance_decision_pr_9001',
  atom_id: 'zz_demo_compliance_decision_pr_9001',
  org_id: 1,
  type: 'decision',
  kind: 'pr_open',
  actor: 'jimil-ct',
  repo: 'jimil-ct/brain-payment-api',
  pr_number: 9001,
  title: 'PR #9001 opened',
  summary: 'Author jimil-ct opened payment webhook hardening PR.',
  change_id: 'zz_demo_compliance_custody_pr_9001',
  verdict: 'proposed',
  created_at: datetime('2026-06-05T08:45:00Z'),
  event_time: datetime('2026-06-05T08:45:00Z'),
  payload: '{"kind":"pr_open","actor":"jimil-ct","repo":"jimil-ct/brain-payment-api","pr_number":9001,"pr_url":"https://github.com/jimil-ct/brain-payment-api/pull/9001"}'
});

CREATE (rev1:Atom:ReviewAtom {
  id: 'zz_demo_compliance_review_pr_9001',
  atom_id: 'zz_demo_compliance_review_pr_9001',
  org_id: 1,
  type: 'review',
  reviewer: 'security-lead@company.com',
  verdict: 'approve',
  is_human: true,
  title: 'Security review approved',
  summary: 'Human reviewer approved HMAC verification and replay protection.',
  change_id: 'zz_demo_compliance_custody_pr_9001',
  created_at: datetime('2026-06-05T09:05:00Z'),
  event_time: datetime('2026-06-05T09:05:00Z'),
  payload: '{"reviewer":"security-lead@company.com","verdict":"approve","is_human":true,"pr_number":9001,"repo":"jimil-ct/brain-payment-api"}'
});

CREATE (verify1:Atom:VerificationAtom {
  id: 'zz_demo_compliance_verify_pr_9001',
  atom_id: 'zz_demo_compliance_verify_pr_9001',
  org_id: 1,
  type: 'verification',
  verdict: 'approve',
  score: 0.96,
  reasons: ['HMAC signature verification present', 'Replay window enforced', 'Human approval captured'],
  title: 'Verification passed',
  summary: 'Secure coding verification passed.',
  change_id: 'zz_demo_compliance_custody_pr_9001',
  created_at: datetime('2026-06-05T09:08:00Z'),
  event_time: datetime('2026-06-05T09:08:00Z')
});

CREATE (merge1:Atom:MergeAtom {
  id: 'zz_demo_compliance_merge_pr_9001',
  atom_id: 'zz_demo_compliance_merge_pr_9001',
  org_id: 1,
  type: 'merge',
  merged_by: 'release-manager@company.com',
  merge_commit_sha: '9001abcdeffedcba9001',
  target_branch: 'main',
  title: 'PR #9001 merged',
  summary: 'Merged after security approval.',
  change_id: 'zz_demo_compliance_custody_pr_9001',
  created_at: datetime('2026-06-05T09:15:00Z'),
  event_time: datetime('2026-06-05T09:15:00Z'),
  payload: '{"merged_by":"release-manager@company.com","merge_commit_sha":"9001abcdeffedcba9001","target_branch":"main"}'
});

CREATE (dep1:Atom:DeployAtom {
  id: 'zz_demo_compliance_deploy_pr_9001',
  atom_id: 'zz_demo_compliance_deploy_pr_9001',
  org_id: 1,
  type: 'deploy',
  title: 'Production deployment for PR #9001',
  summary: 'Production deployment succeeded.',
  change_id: 'zz_demo_compliance_custody_pr_9001',
  environment: 'production',
  state: 'success',
  actor: 'deploy-bot@company.com',
  commit_sha: '9001abcdeffedcba9001',
  completed_at: '2026-06-05T09:30:00Z',
  created_at: datetime('2026-06-05T09:30:00Z'),
  event_time: datetime('2026-06-05T09:30:00Z'),
  payload: '{"external_id":"deploy-prod-9001","source":"github","environment":"production","state":"success","repo":"jimil-ct/brain-payment-api","commit_sha":"9001abcdeffedcba9001","actor":"deploy-bot@company.com","started_at":"2026-06-05T09:20:00Z","completed_at":"2026-06-05T09:30:00Z","target_url":"https://deployments.example.com/prod/9001"}'
});

CREATE (prov1:Atom:ProvenanceAtom {
  id: 'zz_demo_compliance_prov_pr_9001',
  atom_id: 'zz_demo_compliance_prov_pr_9001',
  org_id: 1,
  type: 'provenance',
  change_id: 'zz_demo_compliance_custody_pr_9001',
  agent_id: 'cursor-agent',
  agent_kind: 'cursor',
  agent_version: 'demo',
  trigger: 'pr_event',
  trigger_ref: 'https://github.com/jimil-ct/brain-payment-api/pull/9001',
  prompt_template_hash: 'demo-hash-9001',
  prompt_template_version: 'demo.v1',
  model_id: 'gpt-5.5',
  output_kind: 'code_edit',
  output_hash: 'sha256:demo9001',
  output_summary: 'Implemented signed Stripe webhook verification and replay guard.',
  files_touched: ['backend/services/payments/webhooks.py', 'backend/api/v1/routes/payments.py'],
  human_reviewer: 'security-lead@company.com',
  human_verdict: 'approved',
  human_review_timestamp: datetime('2026-06-05T09:05:00Z'),
  oversight_model: 'human_in_the_loop',
  outcome: 'merged',
  outcome_ref: '9001abcdeffedcba9001',
  outcome_timestamp: datetime('2026-06-05T09:15:00Z'),
  created_at: datetime('2026-06-05T09:00:00Z'),
  event_time: datetime('2026-06-05T09:00:00Z')
});

CREATE (gov1:Atom:GovernanceTraceAtom {
  id: 'zz_demo_compliance_gov_pr_9001',
  atom_id: 'zz_demo_compliance_gov_pr_9001',
  org_id: 1,
  type: 'governance_trace',
  policy_id: 'zz_demo_compliance_policy_review',
  result: 'pass',
  verdict: 'pass',
  pass_rate: 1.0,
  score: 1.0,
  actor: 'cursor-agent',
  surface: 'pr_check',
  title: 'Governance check passed',
  summary: 'Human review, verification, merge, and production deploy evidence captured.',
  change_id: 'zz_demo_compliance_custody_pr_9001',
  created_at: datetime('2026-06-05T09:10:00Z'),
  event_time: datetime('2026-06-05T09:10:00Z')
});

// ---------------------------------------------------------------------------
// Change 2: secure coding violation
// ---------------------------------------------------------------------------
CREATE (c2:Atom:ChangeAtom {
  id: 'zz_demo_compliance_violation_pr_9002',
  atom_id: 'zz_demo_compliance_violation_pr_9002',
  org_id: 1,
  type: 'change',
  title: 'fix: add customer lookup query without tenant filter',
  summary: 'AI-authored customer lookup query missing org_id tenant filter.',
  status: 'reviewing',
  primary_owner: 'ai-bot[cursor]',
  repo: 'jimil-ct/brain-payment-api',
  repo_name: 'jimil-ct/brain-payment-api',
  pr_number: 9002,
  pr_url: 'https://github.com/jimil-ct/brain-payment-api/pull/9002',
  readiness_score: 31,
  readiness_band: 'blocked',
  decision_count: 1,
  risk_count: 1,
  agent_action_count: 1,
  verification_count: 1,
  created_at: datetime('2026-06-05T10:00:00Z'),
  event_time: datetime('2026-06-05T10:00:00Z'),
  payload: '{"title":"fix: add customer lookup query without tenant filter","status":"reviewing","origin":"github_pr","primary_owner":"ai-bot[cursor]","repo_name":"jimil-ct/brain-payment-api","pr_number":9002,"pr_url":"https://github.com/jimil-ct/brain-payment-api/pull/9002","last_event_at":"2026-06-05T10:08:00Z","readiness_score":31,"readiness_band":"blocked","readiness_blocker":"Secure coding violation: missing org_id tenant filter","readiness_missing_signals":["human_review","secure_coding_pass"],"decision_count":1,"risk_count":1,"agent_action_count":1,"verification_count":1}'
});

CREATE (dec2:Atom:DecisionAtom {
  id: 'zz_demo_compliance_decision_pr_9002',
  atom_id: 'zz_demo_compliance_decision_pr_9002',
  org_id: 1,
  type: 'decision',
  kind: 'pr_open',
  actor: 'ai-bot[cursor]',
  repo: 'jimil-ct/brain-payment-api',
  pr_number: 9002,
  title: 'PR #9002 opened',
  summary: 'AI-authored PR opened with risky database query.',
  change_id: 'zz_demo_compliance_violation_pr_9002',
  verdict: 'proposed',
  created_at: datetime('2026-06-05T10:00:00Z'),
  event_time: datetime('2026-06-05T10:00:00Z'),
  payload: '{"kind":"pr_open","actor":"ai-bot[cursor]","repo":"jimil-ct/brain-payment-api","pr_number":9002,"pr_url":"https://github.com/jimil-ct/brain-payment-api/pull/9002"}'
});

CREATE (verify2:Atom:VerificationAtom {
  id: 'zz_demo_compliance_verify_pr_9002',
  atom_id: 'zz_demo_compliance_verify_pr_9002',
  org_id: 1,
  type: 'verification',
  verdict: 'block',
  score: 0.22,
  reasons: ['Database query reads customer records without org_id tenant filter', 'Human approval missing'],
  title: 'Verification blocked',
  summary: 'Secure coding verification blocked the change.',
  change_id: 'zz_demo_compliance_violation_pr_9002',
  explain_narrative: 'The query can leak tenant data because it does not constrain results by org_id.',
  created_at: datetime('2026-06-05T10:05:00Z'),
  event_time: datetime('2026-06-05T10:05:00Z')
});

CREATE (prov2:Atom:ProvenanceAtom {
  id: 'zz_demo_compliance_prov_pr_9002',
  atom_id: 'zz_demo_compliance_prov_pr_9002',
  org_id: 1,
  type: 'provenance',
  change_id: 'zz_demo_compliance_violation_pr_9002',
  agent_id: 'cursor-agent',
  agent_kind: 'cursor',
  trigger: 'pr_event',
  trigger_ref: 'https://github.com/jimil-ct/brain-payment-api/pull/9002',
  prompt_template_hash: 'demo-hash-9002',
  prompt_template_version: 'demo.v1',
  model_id: 'gpt-5.5',
  output_kind: 'code_edit',
  output_hash: 'sha256:demo9002',
  output_summary: 'Added customer lookup query without tenant isolation.',
  files_touched: ['backend/services/payments/customer_lookup.py'],
  human_verdict: 'pending',
  oversight_model: 'human_in_the_loop',
  outcome: 'pending',
  created_at: datetime('2026-06-05T10:01:00Z'),
  event_time: datetime('2026-06-05T10:01:00Z')
});

CREATE (gov2:Atom:GovernanceTraceAtom {
  id: 'zz_demo_compliance_gov_pr_9002',
  atom_id: 'zz_demo_compliance_gov_pr_9002',
  org_id: 1,
  type: 'governance_trace',
  policy_id: 'zz_demo_compliance_policy_secure_coding',
  result: 'block',
  verdict: 'block',
  pass_rate: 0.0,
  score: 0.18,
  actor: 'cursor-agent',
  surface: 'pr_check',
  severity: 'high',
  title: 'Secure coding violation',
  summary: 'Blocked: customer lookup query is missing org_id tenant filter.',
  rationale: 'Every database query in a multi-tenant service must filter by org_id server-side.',
  repo: 'jimil-ct/brain-payment-api',
  paths: ['backend/services/payments/customer_lookup.py'],
  pr_number: 9002,
  change_id: 'zz_demo_compliance_violation_pr_9002',
  created_at: datetime('2026-06-05T10:06:00Z'),
  event_time: datetime('2026-06-05T10:06:00Z')
});

CREATE (threat2:Atom:ThreatAtom {
  id: 'zz_demo_compliance_threat_pr_9002',
  atom_id: 'zz_demo_compliance_threat_pr_9002',
  org_id: 1,
  type: 'threat',
  severity: 'high',
  cwe_id: 'CWE-200',
  title: 'Tenant data exposure risk',
  summary: 'Missing org_id filter can expose customer records across tenants.',
  affected_path: 'backend/services/payments/customer_lookup.py',
  change_id: 'zz_demo_compliance_violation_pr_9002',
  created_at: datetime('2026-06-05T10:06:00Z'),
  event_time: datetime('2026-06-05T10:06:00Z')
});

// ---------------------------------------------------------------------------
// Edges
// ---------------------------------------------------------------------------
MATCH (c:ChangeAtom {id:'zz_demo_compliance_custody_pr_9001'}), (d:DecisionAtom {id:'zz_demo_compliance_decision_pr_9001'})
MERGE (c)-[:HAS_DECISION {org_id: 1}]->(d);
MATCH (c:ChangeAtom {id:'zz_demo_compliance_custody_pr_9001'}), (r:ReviewAtom {id:'zz_demo_compliance_review_pr_9001'})
MERGE (c)-[:HAS_REVIEW {org_id: 1}]->(r);
MATCH (c:ChangeAtom {id:'zz_demo_compliance_custody_pr_9001'}), (v:VerificationAtom {id:'zz_demo_compliance_verify_pr_9001'})
MERGE (c)-[:HAS_VERIFICATION {org_id: 1}]->(v);
MATCH (m:MergeAtom {id:'zz_demo_compliance_merge_pr_9001'}), (c:ChangeAtom {id:'zz_demo_compliance_custody_pr_9001'})
MERGE (m)-[:MERGED {org_id: 1}]->(c);
MATCH (dep:DeployAtom {id:'zz_demo_compliance_deploy_pr_9001'}), (c:ChangeAtom {id:'zz_demo_compliance_custody_pr_9001'})
MERGE (dep)-[:DEPLOYS_CHANGE {org_id: 1}]->(c);
MATCH (p:ProvenanceAtom {id:'zz_demo_compliance_prov_pr_9001'}), (c:ChangeAtom {id:'zz_demo_compliance_custody_pr_9001'})
MERGE (p)-[:PRODUCED_OUTPUT {org_id: 1}]->(c);
MATCH (p:ProvenanceAtom {id:'zz_demo_compliance_prov_pr_9001'}), (pol:PolicyAtom {id:'zz_demo_compliance_policy_review'})
MERGE (p)-[:APPLIED_POLICY {org_id: 1}]->(pol);
MATCH (c:ChangeAtom {id:'zz_demo_compliance_custody_pr_9001'}), (g:GovernanceTraceAtom {id:'zz_demo_compliance_gov_pr_9001'})
MERGE (c)-[:HAS_PLAN_CHECK {org_id: 1}]->(g);

MATCH (c:ChangeAtom {id:'zz_demo_compliance_violation_pr_9002'}), (d:DecisionAtom {id:'zz_demo_compliance_decision_pr_9002'})
MERGE (c)-[:HAS_DECISION {org_id: 1}]->(d);
MATCH (c:ChangeAtom {id:'zz_demo_compliance_violation_pr_9002'}), (v:VerificationAtom {id:'zz_demo_compliance_verify_pr_9002'})
MERGE (c)-[:HAS_VERIFICATION {org_id: 1}]->(v);
MATCH (p:ProvenanceAtom {id:'zz_demo_compliance_prov_pr_9002'}), (c:ChangeAtom {id:'zz_demo_compliance_violation_pr_9002'})
MERGE (p)-[:PRODUCED_OUTPUT {org_id: 1}]->(c);
MATCH (p:ProvenanceAtom {id:'zz_demo_compliance_prov_pr_9002'}), (pol:PolicyAtom {id:'zz_demo_compliance_policy_secure_coding'})
MERGE (p)-[:APPLIED_POLICY {org_id: 1}]->(pol);
MATCH (c:ChangeAtom {id:'zz_demo_compliance_violation_pr_9002'}), (g:GovernanceTraceAtom {id:'zz_demo_compliance_gov_pr_9002'})
MERGE (c)-[:HAS_PLAN_CHECK {org_id: 1}]->(g);
MATCH (c:ChangeAtom {id:'zz_demo_compliance_violation_pr_9002'}), (t:ThreatAtom {id:'zz_demo_compliance_threat_pr_9002'})
MERGE (c)-[:INTRODUCES_RISK {org_id: 1}]->(t);

RETURN 'seeded compliance provenance demo data' AS status;
