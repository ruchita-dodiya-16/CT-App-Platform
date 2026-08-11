// Enterprise Demo Seed — Acme Corp Payment Platform
// ============================================================================
// Scenario: Acme Corp building a payment processing platform over 2 weeks.
// 7 engineers, 2 teams, 4 PRs, 3 services, full threat + governance model.
// Run in Neo4j Browser at http://localhost:7474
// ============================================================================

// ---------- 0. Cleanup any prior run of this seed ----------
MATCH (n) WHERE n.org_id = 'org_acme' DETACH DELETE n;

// ============================================================================
// 1. PEOPLE — 7 engineers
// ============================================================================
CREATE (:Atom:PersonAtom {id: '01JCH0000PERSON_ALICE', org_id: 'org_acme', type: 'person', schema_version: 'atom.v1', source_system: 'ownership_linker', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'alice_chen', summary: 'Backend developer — payments team, Stripe integration lead', payload: '{"handle":"alice_chen","email":"alice.chen@acme-corp.io","team":"payments-team","role":"backend_dev"}'});
CREATE (:Atom:PersonAtom {id: '01JCH0000PERSON_BOB', org_id: 'org_acme', type: 'person', schema_version: 'atom.v1', source_system: 'ownership_linker', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'bob_kumar', summary: 'Backend developer — platform team, user service owner', payload: '{"handle":"bob_kumar","email":"bob.kumar@acme-corp.io","team":"platform-team","role":"backend_dev"}'});
CREATE (:Atom:PersonAtom {id: '01JCH0000PERSON_CAROL', org_id: 'org_acme', type: 'person', schema_version: 'atom.v1', source_system: 'ownership_linker', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'carol_smith', summary: 'Frontend developer — payments team, checkout UI', payload: '{"handle":"carol_smith","email":"carol.smith@acme-corp.io","team":"payments-team","role":"frontend_dev"}'});
CREATE (:Atom:PersonAtom {id: '01JCH0000PERSON_DAVE', org_id: 'org_acme', type: 'person', schema_version: 'atom.v1', source_system: 'ownership_linker', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'dave_jones', summary: 'DevOps engineer — platform team, API gateway and infra', payload: '{"handle":"dave_jones","email":"dave.jones@acme-corp.io","team":"platform-team","role":"devops"}'});
CREATE (:Atom:PersonAtom {id: '01JCH0000PERSON_EVE', org_id: 'org_acme', type: 'person', schema_version: 'atom.v1', source_system: 'ownership_linker', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'eve_security', summary: 'Security engineer — cross-team, AppSec lead', payload: '{"handle":"eve_security","email":"eve.security@acme-corp.io","team":"platform-team","role":"security_engineer"}'});
CREATE (:Atom:PersonAtom {id: '01JCH0000PERSON_FRANK', org_id: 'org_acme', type: 'person', schema_version: 'atom.v1', source_system: 'ownership_linker', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'frank_architect', summary: 'Staff architect — platform team, system design authority', payload: '{"handle":"frank_architect","email":"frank.arch@acme-corp.io","team":"platform-team","role":"architect"}'});
CREATE (:Atom:PersonAtom {id: '01JCH0000PERSON_GRACE', org_id: 'org_acme', type: 'person', schema_version: 'atom.v1', source_system: 'ownership_linker', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'grace_lead', summary: 'Engineering manager — payments team lead', payload: '{"handle":"grace_lead","email":"grace.lead@acme-corp.io","team":"payments-team","role":"eng_manager"}'});

// ============================================================================
// 2. TEAMS — 2 teams
// ============================================================================
CREATE (:Atom:TeamAtom {id: '01JCH0000TEAM_PAYMENTS', org_id: 'org_acme', type: 'team', schema_version: 'atom.v1', source_system: 'ownership_linker', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'payments-team', summary: 'Owns payment-service and checkout flows', payload: '{"team_id":"payments-team","members":["alice_chen","carol_smith","grace_lead"]}'});
CREATE (:Atom:TeamAtom {id: '01JCH0000TEAM_PLATFORM', org_id: 'org_acme', type: 'team', schema_version: 'atom.v1', source_system: 'ownership_linker', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'platform-team', summary: 'Owns user-service, api-gateway, and shared infra', payload: '{"team_id":"platform-team","members":["bob_kumar","dave_jones","eve_security","frank_architect"]}'});

// ============================================================================
// 3. REPO
// ============================================================================
CREATE (:Atom:RepoAtom {id: '01JCH0000REPO_ACME', org_id: 'org_acme', type: 'repo', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'acme-corp/acme-payments', summary: 'Acme Corp payment processing platform monorepo', repo: 'acme-corp/acme-payments', path: '', payload: '{"full_name":"acme-corp/acme-payments","default_branch":"main","language":"Python","url":"https://github.com/acme-corp/acme-payments"}'});

// ============================================================================
// 4. SERVICES — 3 microservices
// ============================================================================
CREATE (:Atom:ServiceAtom {id: '01JCH0000SVC_PAYMENT', org_id: 'org_acme', type: 'service', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'payment-service', summary: 'Core payment processing — Stripe integration, charge/refund lifecycle', repo: 'acme-corp/acme-payments', path: 'services/payment/', payload: '{"service_id":"payment-service","tier":"critical","language":"python","port":8001}'});
CREATE (:Atom:ServiceAtom {id: '01JCH0000SVC_USER', org_id: 'org_acme', type: 'service', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'user-service', summary: 'User management — authentication, multi-tenancy, profiles', repo: 'acme-corp/acme-payments', path: 'services/user/', payload: '{"service_id":"user-service","tier":"standard","language":"python","port":8002}'});
CREATE (:Atom:ServiceAtom {id: '01JCH0000SVC_GATEWAY', org_id: 'org_acme', type: 'service', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'api-gateway', summary: 'Public API gateway — rate limiting, auth, request routing', repo: 'acme-corp/acme-payments', path: 'services/gateway/', payload: '{"service_id":"api-gateway","tier":"critical","language":"python","port":8000}'});

// ============================================================================
// 5. CODE ATOMS — 5 key files
// ============================================================================
CREATE (:Atom:CodeAtom {id: '01JCH0000CODE_PAYGW', org_id: 'org_acme', type: 'code', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-05-01T10:00:00Z'), ingest_time: datetime('2026-05-01T10:00:01Z'), valid_from: datetime('2026-05-01T10:00:01Z'), title: 'payment_gateway.py', summary: 'Main payment gateway module — orchestrates Stripe charge/refund flows, webhook handling, idempotency keys', repo: 'acme-corp/acme-payments', path: 'services/payment/payment_gateway.py', payload: '{"language":"python","lines":245,"functions":["process_payment","handle_refund","verify_webhook","create_idempotency_key"]}'});
CREATE (:Atom:CodeAtom {id: '01JCH0000CODE_STRIPE', org_id: 'org_acme', type: 'code', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-05-01T10:00:00Z'), ingest_time: datetime('2026-05-01T10:00:01Z'), valid_from: datetime('2026-05-01T10:00:01Z'), title: 'stripe_client.py', summary: 'Low-level Stripe SDK wrapper — manages API keys, retries, error mapping', repo: 'acme-corp/acme-payments', path: 'services/payment/stripe_client.py', payload: '{"language":"python","lines":120,"functions":["create_charge","create_customer","retrieve_balance"]}'});
CREATE (:Atom:CodeAtom {id: '01JCH0000CODE_AUTH', org_id: 'org_acme', type: 'code', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-05-02T11:00:00Z'), ingest_time: datetime('2026-05-02T11:00:01Z'), valid_from: datetime('2026-05-02T11:00:01Z'), title: 'auth_middleware.py', summary: 'JWT authentication middleware — token validation, tenant context injection, permission checks', repo: 'acme-corp/acme-payments', path: 'services/gateway/auth_middleware.py', payload: '{"language":"python","lines":95,"functions":["validate_token","inject_tenant_context","check_permissions"]}'});
CREATE (:Atom:CodeAtom {id: '01JCH0000CODE_USERSVC', org_id: 'org_acme', type: 'code', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-05-03T09:00:00Z'), ingest_time: datetime('2026-05-03T09:00:01Z'), valid_from: datetime('2026-05-03T09:00:01Z'), title: 'user_service.py', summary: 'User CRUD operations — multi-tenant user model, profile management, org-scoped queries', repo: 'acme-corp/acme-payments', path: 'services/user/user_service.py', payload: '{"language":"python","lines":180,"functions":["create_user","get_user","update_user","list_users_by_tenant"]}'});
CREATE (:Atom:CodeAtom {id: '01JCH0000CODE_RATE', org_id: 'org_acme', type: 'code', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-05-05T14:00:00Z'), ingest_time: datetime('2026-05-05T14:00:01Z'), valid_from: datetime('2026-05-05T14:00:01Z'), title: 'rate_limiter.py', summary: 'Token bucket rate limiter — Redis-backed, per-tenant and per-endpoint limits', repo: 'acme-corp/acme-payments', path: 'services/gateway/rate_limiter.py', payload: '{"language":"python","lines":110,"functions":["check_rate_limit","refill_bucket","get_client_key","configure_limits"]}'});

// ============================================================================
// 6. FUNCTION ATOMS — 5 key functions
// ============================================================================
CREATE (:Atom:FunctionAtom {id: '01JCH0000FN_PROCESSPAY', org_id: 'org_acme', type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-05-01T10:00:00Z'), ingest_time: datetime('2026-05-01T10:00:02Z'), valid_from: datetime('2026-05-01T10:00:02Z'), title: 'process_payment', summary: 'Orchestrates full payment flow: validates card, creates Stripe charge, records transaction, emits event', repo: 'acme-corp/acme-payments', path: 'services/payment/payment_gateway.py', payload: '{"name":"process_payment","start_line":45,"end_line":98,"complexity":12}'});
CREATE (:Atom:FunctionAtom {id: '01JCH0000FN_VALIDATE', org_id: 'org_acme', type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-05-01T10:00:00Z'), ingest_time: datetime('2026-05-01T10:00:02Z'), valid_from: datetime('2026-05-01T10:00:02Z'), title: 'validate_card', summary: 'Validates card number (Luhn), expiry, CVV format before Stripe tokenization', repo: 'acme-corp/acme-payments', path: 'services/payment/stripe_client.py', payload: '{"name":"validate_card","start_line":22,"end_line":55,"complexity":6}'});
CREATE (:Atom:FunctionAtom {id: '01JCH0000FN_CUSTOMER', org_id: 'org_acme', type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-05-01T10:00:00Z'), ingest_time: datetime('2026-05-01T10:00:02Z'), valid_from: datetime('2026-05-01T10:00:02Z'), title: 'create_customer', summary: 'Creates Stripe customer record with tenant metadata, stores mapping in local DB', repo: 'acme-corp/acme-payments', path: 'services/payment/stripe_client.py', payload: '{"name":"create_customer","start_line":58,"end_line":82,"complexity":4}'});
CREATE (:Atom:FunctionAtom {id: '01JCH0000FN_RATELIMIT', org_id: 'org_acme', type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-05-05T14:00:00Z'), ingest_time: datetime('2026-05-05T14:00:02Z'), valid_from: datetime('2026-05-05T14:00:02Z'), title: 'check_rate_limit', summary: 'Token bucket check — atomically decrements Redis counter, returns allow/deny with retry-after header', repo: 'acme-corp/acme-payments', path: 'services/gateway/rate_limiter.py', payload: '{"name":"check_rate_limit","start_line":18,"end_line":52,"complexity":7}'});
CREATE (:Atom:FunctionAtom {id: '01JCH0000FN_SANITIZE', org_id: 'org_acme', type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-05-04T16:00:00Z'), ingest_time: datetime('2026-05-04T16:00:02Z'), valid_from: datetime('2026-05-04T16:00:02Z'), title: 'sanitize_logs', summary: 'Strips PII (card numbers, emails, SSNs) from log payloads before writing to stdout', repo: 'acme-corp/acme-payments', path: 'services/payment/payment_gateway.py', payload: '{"name":"sanitize_logs","start_line":200,"end_line":235,"complexity":5}'});

// ============================================================================
// 7. DEPENDENCY ATOMS — 4 packages
// ============================================================================
CREATE (:Atom:DependencyAtom {id: '01JCH0000DEP_STRIPE', org_id: 'org_acme', type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, event_time: datetime('2026-05-01T10:00:00Z'), ingest_time: datetime('2026-05-01T10:00:03Z'), valid_from: datetime('2026-05-01T10:00:03Z'), name: 'stripe', version: '5.4.0', ecosystem: 'pypi', title: 'stripe==5.4.0', summary: 'Stripe Python SDK for payment processing', repo: 'acme-corp/acme-payments', path: 'requirements.txt', payload: '{"name":"stripe","version":"5.4.0","ecosystem":"pypi"}'});
CREATE (:Atom:DependencyAtom {id: '01JCH0000DEP_FASTAPI', org_id: 'org_acme', type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, event_time: datetime('2026-05-01T10:00:00Z'), ingest_time: datetime('2026-05-01T10:00:03Z'), valid_from: datetime('2026-05-01T10:00:03Z'), name: 'fastapi', version: '0.109.0', ecosystem: 'pypi', title: 'fastapi==0.109.0', summary: 'Modern async Python web framework', repo: 'acme-corp/acme-payments', path: 'requirements.txt', payload: '{"name":"fastapi","version":"0.109.0","ecosystem":"pypi"}'});
CREATE (:Atom:DependencyAtom {id: '01JCH0000DEP_SQLA', org_id: 'org_acme', type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, event_time: datetime('2026-05-01T10:00:00Z'), ingest_time: datetime('2026-05-01T10:00:03Z'), valid_from: datetime('2026-05-01T10:00:03Z'), name: 'sqlalchemy', version: '2.0.25', ecosystem: 'pypi', title: 'sqlalchemy==2.0.25', summary: 'SQL toolkit and ORM', repo: 'acme-corp/acme-payments', path: 'requirements.txt', payload: '{"name":"sqlalchemy","version":"2.0.25","ecosystem":"pypi"}'});
CREATE (:Atom:DependencyAtom {id: '01JCH0000DEP_PYJWT', org_id: 'org_acme', type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, event_time: datetime('2026-05-01T10:00:00Z'), ingest_time: datetime('2026-05-01T10:00:03Z'), valid_from: datetime('2026-05-01T10:00:03Z'), name: 'pyjwt', version: '2.8.0', ecosystem: 'pypi', title: 'pyjwt==2.8.0', summary: 'JSON Web Token implementation for Python', repo: 'acme-corp/acme-payments', path: 'requirements.txt', payload: '{"name":"pyjwt","version":"2.8.0","ecosystem":"pypi"}'});

// ============================================================================
// 8. CHANGES — 4 PRs as Change atoms
// ============================================================================
CREATE (:Atom:ChangeAtom {
  id: '01JCH0000CHG_PR142',
  org_id: 'org_acme',
  type: 'change',
  schema_version: 'atom.v1',
  source_system: 'change_correlator',
  detection_method: 'deterministic',
  confidence: 1.0,
  change_id: '01JCH0000CHG_PR142',
  change_id_confidence: 1.0,
  event_time: datetime('2026-05-01T10:30:00Z'),
  ingest_time: datetime('2026-05-01T10:30:01Z'),
  valid_from: datetime('2026-05-01T10:30:01Z'),
  title: 'Add Stripe payment gateway integration',
  summary: 'Implements Stripe SDK wrapper, payment gateway orchestration, webhook verification, and idempotency key management.',
  evidence: 'PR #142 — 3 files, 365 additions',
  status: 'merged',
  primary_owner: 'alice_chen',
  readiness_score: 82,
  readiness_band: 'ready',
  repo: 'acme-corp/acme-payments',
  path: '',
  files_json: '["services/payment/payment_gateway.py","services/payment/stripe_client.py","requirements.txt"]',
  affected_services_json: '["payment-service"]',
  severity: 'medium',
  payload: '{"origin":"pull_request","pr_number":142,"pr_url":"https://github.com/acme-corp/acme-payments/pull/142","readiness_score":82,"readiness_band":"ready","readiness_components":{"plan_check":0.9,"ci":0.92,"risk":0.75,"human_review":1.0,"precedent":0.85,"rollback":1.0,"antipattern":0.95,"service_crit":0.72,"agent_track":1.0},"readiness_weights_version":"prs_v2","readiness_confidence":0.91}'
});

CREATE (:Atom:ChangeAtom {
  id: '01JCH0000CHG_PR143',
  org_id: 'org_acme',
  type: 'change',
  schema_version: 'atom.v1',
  source_system: 'change_correlator',
  detection_method: 'deterministic',
  confidence: 1.0,
  change_id: '01JCH0000CHG_PR143',
  change_id_confidence: 1.0,
  event_time: datetime('2026-05-04T16:00:00Z'),
  ingest_time: datetime('2026-05-04T16:00:01Z'),
  valid_from: datetime('2026-05-04T16:00:01Z'),
  title: 'Fix PII leak in payment logs',
  summary: 'Adds sanitize_logs function to strip card numbers, emails, and SSNs before writing to stdout. Resolves SOC2 audit finding.',
  evidence: 'PR #143 — 1 file, 48 additions, security hotfix',
  status: 'merged',
  primary_owner: 'eve_security',
  readiness_score: 95,
  readiness_band: 'ready',
  repo: 'acme-corp/acme-payments',
  path: '',
  files_json: '["services/payment/payment_gateway.py"]',
  affected_services_json: '["payment-service"]',
  severity: 'high',
  payload: '{"origin":"pull_request","pr_number":143,"pr_url":"https://github.com/acme-corp/acme-payments/pull/143","readiness_score":95,"readiness_band":"ready","readiness_components":{"plan_check":1.0,"ci":1.0,"risk":0.95,"human_review":1.0,"precedent":0.95,"rollback":1.0,"antipattern":1.0,"service_crit":0.88,"agent_track":1.0},"readiness_weights_version":"prs_v2","readiness_confidence":0.98}'
});

CREATE (:Atom:ChangeAtom {
  id: '01JCH0000CHG_PR144',
  org_id: 'org_acme',
  type: 'change',
  schema_version: 'atom.v1',
  source_system: 'change_correlator',
  detection_method: 'deterministic',
  confidence: 1.0,
  change_id: '01JCH0000CHG_PR144',
  change_id_confidence: 1.0,
  event_time: datetime('2026-05-08T11:00:00Z'),
  ingest_time: datetime('2026-05-08T11:00:01Z'),
  valid_from: datetime('2026-05-08T11:00:01Z'),
  title: 'Refactor user service for multi-tenancy',
  summary: 'Rewrites user service to scope all queries by tenant_id. Adds tenant context middleware, migrates DB schema to partitioned tables.',
  evidence: 'PR #144 — 2 files, 210 additions, 85 deletions',
  status: 'open',
  primary_owner: 'bob_kumar',
  readiness_score: 71,
  readiness_band: 'warn',
  repo: 'acme-corp/acme-payments',
  path: '',
  files_json: '["services/user/user_service.py","services/gateway/auth_middleware.py"]',
  affected_services_json: '["user-service","api-gateway"]',
  severity: 'medium',
  payload: '{"origin":"pull_request","pr_number":144,"pr_url":"https://github.com/acme-corp/acme-payments/pull/144","readiness_score":71,"readiness_band":"warn","readiness_components":{"plan_check":0.75,"ci":0.8,"risk":0.65,"human_review":0.5,"precedent":0.7,"rollback":0.85,"antipattern":0.8,"service_crit":0.52,"agent_track":1.0},"readiness_weights_version":"prs_v2","readiness_confidence":0.78}'
});

CREATE (:Atom:ChangeAtom {
  id: '01JCH0000CHG_PR145',
  org_id: 'org_acme',
  type: 'change',
  schema_version: 'atom.v1',
  source_system: 'change_correlator',
  detection_method: 'deterministic',
  confidence: 1.0,
  change_id: '01JCH0000CHG_PR145',
  change_id_confidence: 1.0,
  event_time: datetime('2026-05-10T14:00:00Z'),
  ingest_time: datetime('2026-05-10T14:00:01Z'),
  valid_from: datetime('2026-05-10T14:00:01Z'),
  title: 'Add rate limiting to public API',
  summary: 'Implements Redis-backed token bucket rate limiter with per-tenant and per-endpoint limits. Adds retry-after headers.',
  evidence: 'PR #145 — 1 file, 110 additions',
  status: 'merged',
  primary_owner: 'dave_jones',
  readiness_score: 88,
  readiness_band: 'ready',
  repo: 'acme-corp/acme-payments',
  path: '',
  files_json: '["services/gateway/rate_limiter.py"]',
  affected_services_json: '["api-gateway"]',
  severity: 'low',
  payload: '{"origin":"pull_request","pr_number":145,"pr_url":"https://github.com/acme-corp/acme-payments/pull/145","readiness_score":88,"readiness_band":"ready","readiness_components":{"plan_check":1.0,"ci":0.94,"risk":0.85,"human_review":1.0,"precedent":0.8,"rollback":0.95,"antipattern":0.92,"service_crit":0.76,"agent_track":1.0},"readiness_weights_version":"prs_v2","readiness_confidence":0.9}'
});

// ============================================================================
// 9. INTENT ATOMS — one per PR
// ============================================================================
CREATE (:Atom:IntentAtom {id: '01JCH0000INTENT_142', org_id: 'org_acme', type: 'intent', schema_version: 'atom.v1', source_system: 'change_correlator', detection_method: 'llm_extract', confidence: 0.92, change_id: '01JCH0000CHG_PR142', change_id_confidence: 1.0, event_time: datetime('2026-05-01T10:30:00Z'), ingest_time: datetime('2026-05-01T10:30:02Z'), valid_from: datetime('2026-05-01T10:30:02Z'), title: 'Integrate Stripe for payment processing', summary: 'Enable the platform to accept credit card payments via Stripe. Must support charges, refunds, webhook verification, and idempotent retries.', evidence: 'PR #142 description + commit messages', repo: 'acme-corp/acme-payments', path: '', payload: '{"scope":"payment-service","modules":["stripe_client","payment_gateway"],"languages":["python"]}'});
CREATE (:Atom:IntentAtom {id: '01JCH0000INTENT_143', org_id: 'org_acme', type: 'intent', schema_version: 'atom.v1', source_system: 'change_correlator', detection_method: 'llm_extract', confidence: 0.95, change_id: '01JCH0000CHG_PR143', change_id_confidence: 1.0, event_time: datetime('2026-05-04T16:00:00Z'), ingest_time: datetime('2026-05-04T16:00:02Z'), valid_from: datetime('2026-05-04T16:00:02Z'), title: 'Eliminate PII exposure in payment logs', summary: 'Prevent card numbers, emails, and SSNs from appearing in application logs. SOC2 compliance requirement.', evidence: 'PR #143 description + security ticket SEC-891', repo: 'acme-corp/acme-payments', path: '', payload: '{"scope":"payment-service","compliance":"SOC2","urgency":"high"}'});
CREATE (:Atom:IntentAtom {id: '01JCH0000INTENT_144', org_id: 'org_acme', type: 'intent', schema_version: 'atom.v1', source_system: 'change_correlator', detection_method: 'llm_extract', confidence: 0.88, change_id: '01JCH0000CHG_PR144', change_id_confidence: 1.0, event_time: datetime('2026-05-08T11:00:00Z'), ingest_time: datetime('2026-05-08T11:00:02Z'), valid_from: datetime('2026-05-08T11:00:02Z'), title: 'Enable multi-tenant user isolation', summary: 'Refactor user service to support multiple tenants with strict data isolation. Required for enterprise tier launch.', evidence: 'PR #144 description + architecture RFC', repo: 'acme-corp/acme-payments', path: '', payload: '{"scope":"user-service","modules":["user_service","auth_middleware"],"languages":["python"]}'});
CREATE (:Atom:IntentAtom {id: '01JCH0000INTENT_145', org_id: 'org_acme', type: 'intent', schema_version: 'atom.v1', source_system: 'change_correlator', detection_method: 'llm_extract', confidence: 0.90, change_id: '01JCH0000CHG_PR145', change_id_confidence: 1.0, event_time: datetime('2026-05-10T14:00:00Z'), ingest_time: datetime('2026-05-10T14:00:02Z'), valid_from: datetime('2026-05-10T14:00:02Z'), title: 'Protect public API from abuse', summary: 'Add rate limiting to prevent API abuse and DDoS. Token bucket algorithm with Redis backend for distributed coordination.', evidence: 'PR #145 description + incident postmortem', repo: 'acme-corp/acme-payments', path: '', payload: '{"scope":"api-gateway","algorithm":"token_bucket","backend":"redis"}'});

// ============================================================================
// 10. DECISION ATOMS — 3 architectural decisions
// ============================================================================
CREATE (:Atom:DecisionAtom {id: '01JCH0000DEC_STRIPE', org_id: 'org_acme', type: 'decision', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'llm_extract', confidence: 0.90, change_id: '01JCH0000CHG_PR142', change_id_confidence: 1.0, event_time: datetime('2026-04-30T15:00:00Z'), ingest_time: datetime('2026-04-30T15:00:01Z'), valid_from: datetime('2026-04-30T15:00:01Z'), title: 'Use Stripe over Adyen for payment processing', summary: 'Selected Stripe over Adyen: better Python SDK, faster integration timeline, lower per-transaction fees for our volume. Trade-off: less EU coverage.', evidence: 'Architecture decision meeting 2026-04-30 + Slack thread', repo: 'acme-corp/acme-payments', path: '', payload: '{"kind":"technology","alternatives":["Adyen","Braintree"],"decision_makers":["alice_chen","frank_architect","grace_lead"],"rationale":"Better SDK, faster integration, lower fees"}'});
CREATE (:Atom:DecisionAtom {id: '01JCH0000DEC_TENANT', org_id: 'org_acme', type: 'decision', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'llm_extract', confidence: 0.88, change_id: '01JCH0000CHG_PR144', change_id_confidence: 1.0, event_time: datetime('2026-05-06T10:00:00Z'), ingest_time: datetime('2026-05-06T10:00:01Z'), valid_from: datetime('2026-05-06T10:00:01Z'), title: 'Adopt multi-tenant user model with row-level isolation', summary: 'Chose shared-database, row-level-security approach over separate databases per tenant. Balances isolation guarantees with operational simplicity.', evidence: 'RFC-042 multi-tenancy + architecture review', repo: 'acme-corp/acme-payments', path: '', payload: '{"kind":"architecture","alternatives":["database-per-tenant","schema-per-tenant"],"decision_makers":["bob_kumar","frank_architect"],"rationale":"Operational simplicity with RLS providing adequate isolation"}'});
CREATE (:Atom:DecisionAtom {id: '01JCH0000DEC_RATELIMIT', org_id: 'org_acme', type: 'decision', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'llm_extract', confidence: 0.85, change_id: '01JCH0000CHG_PR145', change_id_confidence: 1.0, event_time: datetime('2026-05-09T09:00:00Z'), ingest_time: datetime('2026-05-09T09:00:01Z'), valid_from: datetime('2026-05-09T09:00:01Z'), title: 'Token bucket rate limiting over sliding window', summary: 'Token bucket chosen for burst tolerance and Redis atomicity. Sliding window log rejected due to higher memory overhead at scale.', evidence: 'Design doc + dave_jones benchmark results', repo: 'acme-corp/acme-payments', path: '', payload: '{"kind":"design","alternatives":["sliding_window_log","fixed_window","leaky_bucket"],"decision_makers":["dave_jones","frank_architect"],"rationale":"Better burst tolerance, atomic Redis operations, lower memory"}'});

// ============================================================================
// 11. REVIEW ATOMS — code reviews on PRs
// ============================================================================
CREATE (:Atom:ReviewAtom {id: '01JCH0000REV_142_FRANK', org_id: 'org_acme', type: 'review', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: '01JCH0000CHG_PR142', change_id_confidence: 1.0, event_time: datetime('2026-05-02T09:00:00Z'), ingest_time: datetime('2026-05-02T09:00:01Z'), valid_from: datetime('2026-05-02T09:00:01Z'), title: 'Approved by frank_architect', summary: 'Architecture review passed. Approved Stripe integration pattern, noted webhook retry logic is solid.', repo: 'acme-corp/acme-payments', payload: '{"reviewer":"frank_architect","state":"approved","pr_number":142,"comments":2}'});
CREATE (:Atom:ReviewAtom {id: '01JCH0000REV_143_EVE', org_id: 'org_acme', type: 'review', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: '01JCH0000CHG_PR143', change_id_confidence: 1.0, event_time: datetime('2026-05-04T17:30:00Z'), ingest_time: datetime('2026-05-04T17:30:01Z'), valid_from: datetime('2026-05-04T17:30:01Z'), title: 'Approved by grace_lead', summary: 'Security fix approved by eng manager. Verified regex patterns cover all PII patterns in SOC2 scope.', repo: 'acme-corp/acme-payments', payload: '{"reviewer":"grace_lead","state":"approved","pr_number":143,"comments":1}'});
CREATE (:Atom:ReviewAtom {id: '01JCH0000REV_144_FRANK', org_id: 'org_acme', type: 'review', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: '01JCH0000CHG_PR144', change_id_confidence: 1.0, event_time: datetime('2026-05-09T15:00:00Z'), ingest_time: datetime('2026-05-09T15:00:01Z'), valid_from: datetime('2026-05-09T15:00:01Z'), title: 'Changes requested by frank_architect', summary: 'Requested additional tenant isolation tests and migration rollback plan before approval.', repo: 'acme-corp/acme-payments', payload: '{"reviewer":"frank_architect","state":"changes_requested","pr_number":144,"comments":5}'});
CREATE (:Atom:ReviewAtom {id: '01JCH0000REV_145_EVE', org_id: 'org_acme', type: 'review', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: '01JCH0000CHG_PR145', change_id_confidence: 1.0, event_time: datetime('2026-05-11T10:00:00Z'), ingest_time: datetime('2026-05-11T10:00:01Z'), valid_from: datetime('2026-05-11T10:00:01Z'), title: 'Approved by eve_security', summary: 'Security review passed. Rate limiter correctly prevents bypass via header manipulation.', repo: 'acme-corp/acme-payments', payload: '{"reviewer":"eve_security","state":"approved","pr_number":145,"comments":3}'});

// ============================================================================
// 12. MERGE ATOMS — for merged PRs (142, 143, 145)
// ============================================================================
CREATE (:Atom:MergeAtom {id: '01JCH0000MERGE_142', org_id: 'org_acme', type: 'merge', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: '01JCH0000CHG_PR142', change_id_confidence: 1.0, event_time: datetime('2026-05-03T11:00:00Z'), ingest_time: datetime('2026-05-03T11:00:01Z'), valid_from: datetime('2026-05-03T11:00:01Z'), title: 'PR #142 merged to main', summary: 'Stripe payment gateway integration merged by alice_chen after 2 approvals.', repo: 'acme-corp/acme-payments', payload: '{"pr_number":142,"merged_by":"alice_chen","merge_commit":"abc1234","base_branch":"main","approvals":2}'});
CREATE (:Atom:MergeAtom {id: '01JCH0000MERGE_143', org_id: 'org_acme', type: 'merge', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: '01JCH0000CHG_PR143', change_id_confidence: 1.0, event_time: datetime('2026-05-05T09:00:00Z'), ingest_time: datetime('2026-05-05T09:00:01Z'), valid_from: datetime('2026-05-05T09:00:01Z'), title: 'PR #143 merged to main', summary: 'PII leak fix merged by eve_security as priority security hotfix.', repo: 'acme-corp/acme-payments', payload: '{"pr_number":143,"merged_by":"eve_security","merge_commit":"def5678","base_branch":"main","approvals":1,"fast_track":true}'});
CREATE (:Atom:MergeAtom {id: '01JCH0000MERGE_145', org_id: 'org_acme', type: 'merge', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: '01JCH0000CHG_PR145', change_id_confidence: 1.0, event_time: datetime('2026-05-12T10:00:00Z'), ingest_time: datetime('2026-05-12T10:00:01Z'), valid_from: datetime('2026-05-12T10:00:01Z'), title: 'PR #145 merged to main', summary: 'Rate limiting merged by dave_jones after security and architecture approval.', repo: 'acme-corp/acme-payments', payload: '{"pr_number":145,"merged_by":"dave_jones","merge_commit":"ghi9012","base_branch":"main","approvals":2}'});

// ============================================================================
// 13. DISCUSSION ATOMS — Slack threads (5)
// ============================================================================
CREATE (:Atom:DiscussionAtom {id: '01JCH0000DISC_STRIPE', org_id: 'org_acme', type: 'discussion', schema_version: 'atom.v1', source_system: 'slack_extractor', confidence: 0.85, change_id: '01JCH0000CHG_PR142', change_id_confidence: 0.9, event_time: datetime('2026-04-30T14:00:00Z'), ingest_time: datetime('2026-04-30T14:00:01Z'), valid_from: datetime('2026-04-30T14:00:01Z'), title: 'Stripe vs Adyen architecture debate', summary: 'Team discussed Stripe vs Adyen. Frank raised EU coverage concern. Alice showed Stripe SDK is 3x faster to integrate. Grace made final call for Stripe.', repo: 'acme-corp/acme-payments', path: '', payload: '{"channel":"#payments-arch","thread_ts":"1714484400.001","participants":["alice_chen","frank_architect","grace_lead","carol_smith"],"message_count":18}'});
CREATE (:Atom:DiscussionAtom {id: '01JCH0000DISC_PII', org_id: 'org_acme', type: 'discussion', schema_version: 'atom.v1', source_system: 'slack_extractor', confidence: 0.88, change_id: '01JCH0000CHG_PR143', change_id_confidence: 0.95, event_time: datetime('2026-05-04T14:00:00Z'), ingest_time: datetime('2026-05-04T14:00:01Z'), valid_from: datetime('2026-05-04T14:00:01Z'), title: 'PII leak incident response thread', summary: 'Eve discovered card numbers in CloudWatch logs during SOC2 prep. Escalated to grace_lead. Alice confirmed payment_gateway.py was logging full request bodies.', repo: 'acme-corp/acme-payments', path: '', payload: '{"channel":"#security-incidents","thread_ts":"1714833600.005","participants":["eve_security","grace_lead","alice_chen"],"message_count":12,"severity":"high"}'});
CREATE (:Atom:DiscussionAtom {id: '01JCH0000DISC_TENANT', org_id: 'org_acme', type: 'discussion', schema_version: 'atom.v1', source_system: 'slack_extractor', confidence: 0.82, change_id: '01JCH0000CHG_PR144', change_id_confidence: 0.85, event_time: datetime('2026-05-07T10:00:00Z'), ingest_time: datetime('2026-05-07T10:00:01Z'), valid_from: datetime('2026-05-07T10:00:01Z'), title: 'Multi-tenancy approach discussion', summary: 'Bob proposed RLS approach. Frank questioned performance at scale. Agreed to benchmark with 100 tenants before final decision. Dave offered to set up test infra.', repo: 'acme-corp/acme-payments', path: '', payload: '{"channel":"#platform-eng","thread_ts":"1715076000.003","participants":["bob_kumar","frank_architect","dave_jones"],"message_count":22}'});
CREATE (:Atom:DiscussionAtom {id: '01JCH0000DISC_REVIEW', org_id: 'org_acme', type: 'discussion', schema_version: 'atom.v1', source_system: 'slack_extractor', confidence: 0.80, change_id: '01JCH0000CHG_PR144', change_id_confidence: 0.8, event_time: datetime('2026-05-09T16:00:00Z'), ingest_time: datetime('2026-05-09T16:00:01Z'), valid_from: datetime('2026-05-09T16:00:01Z'), title: 'PR #144 review feedback thread', summary: 'Frank shared detailed review feedback in Slack. Requested migration rollback testing. Bob agreed to add integration tests before re-requesting review.', repo: 'acme-corp/acme-payments', path: '', payload: '{"channel":"#platform-eng","thread_ts":"1715270400.007","participants":["bob_kumar","frank_architect","eve_security"],"message_count":8}'});
CREATE (:Atom:DiscussionAtom {id: '01JCH0000DISC_INCIDENT', org_id: 'org_acme', type: 'discussion', schema_version: 'atom.v1', source_system: 'slack_extractor', confidence: 0.90, change_id: '01JCH0000CHG_PR145', change_id_confidence: 0.85, event_time: datetime('2026-05-09T22:00:00Z'), ingest_time: datetime('2026-05-09T22:00:01Z'), valid_from: datetime('2026-05-09T22:00:01Z'), title: 'Payment timeout incident response', summary: 'API gateway overwhelmed by traffic spike caused payment timeouts. Dave identified lack of rate limiting as root cause. Led to PR #145.', repo: 'acme-corp/acme-payments', path: '', payload: '{"channel":"#incidents","thread_ts":"1715292000.001","participants":["dave_jones","alice_chen","grace_lead","eve_security"],"message_count":31,"incident_id":"INC-2026-0042"}'});

// ============================================================================
// 14. THREAT ATOMS — 3 threats
// ============================================================================
CREATE (:Atom:ThreatAtom {id: '01JCH0000THREAT_PII', org_id: 'org_acme', type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'regex_scan', confidence: 0.92, change_id: '01JCH0000CHG_PR143', change_id_confidence: 1.0, event_time: datetime('2026-05-04T15:00:00Z'), ingest_time: datetime('2026-05-04T15:00:01Z'), valid_from: datetime('2026-05-04T15:00:01Z'), title: 'PII leak in payment logs', summary: 'Payment gateway logs full request payloads including card numbers, CVVs, and customer emails to stdout without sanitization.', severity: 'high', repo: 'acme-corp/acme-payments', path: 'services/payment/payment_gateway.py', payload: '{"cwe_id":"CWE-532","affected_repo":"acme-corp/acme-payments","affected_path":"services/payment/payment_gateway.py","pattern":"logger.info(request.body)","line":178,"remediation":"Add sanitize_logs() before logging"}'});
CREATE (:Atom:ThreatAtom {id: '01JCH0000THREAT_SQLI', org_id: 'org_acme', type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'regex_scan', confidence: 0.88, change_id: '01JCH0000CHG_PR144', change_id_confidence: 1.0, event_time: datetime('2026-05-08T12:00:00Z'), ingest_time: datetime('2026-05-08T12:00:01Z'), valid_from: datetime('2026-05-08T12:00:01Z'), title: 'SQL injection risk in tenant query', summary: 'User service constructs tenant-scoped query with f-string interpolation of tenant_id parameter. Could allow cross-tenant data access.', severity: 'medium', repo: 'acme-corp/acme-payments', path: 'services/user/user_service.py', payload: '{"cwe_id":"CWE-89","affected_repo":"acme-corp/acme-payments","affected_path":"services/user/user_service.py","pattern":"sql_format_string","line":67,"remediation":"Use parameterized queries via SQLAlchemy ORM"}'});
CREATE (:Atom:ThreatAtom {id: '01JCH0000THREAT_BYPASS', org_id: 'org_acme', type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'llm_analysis', confidence: 0.78, change_id: '01JCH0000CHG_PR145', change_id_confidence: 1.0, event_time: datetime('2026-05-10T15:00:00Z'), ingest_time: datetime('2026-05-10T15:00:01Z'), valid_from: datetime('2026-05-10T15:00:01Z'), title: 'Rate limiting bypass via X-Forwarded-For spoofing', summary: 'Rate limiter uses X-Forwarded-For header for client identification without validating trusted proxy chain. Attacker can rotate IPs to bypass limits.', severity: 'medium', repo: 'acme-corp/acme-payments', path: 'services/gateway/rate_limiter.py', payload: '{"cwe_id":"CWE-346","affected_repo":"acme-corp/acme-payments","affected_path":"services/gateway/rate_limiter.py","pattern":"request.headers[X-Forwarded-For]","line":35,"remediation":"Validate X-Forwarded-For against trusted proxy list"}'});

// ============================================================================
// 15. CWE ATOMS — referenced by threats
// ============================================================================
CREATE (:Atom:CweAtom {id: '01JCH0000CWE_532', org_id: 'org_acme', type: 'cwe', schema_version: 'atom.v1', source_system: 'mitre_cwe', confidence: 1.0, event_time: datetime('2026-01-01T00:00:00Z'), ingest_time: datetime('2026-01-01T00:00:00Z'), valid_from: datetime('2026-01-01T00:00:00Z'), title: 'CWE-532: Insertion of Sensitive Information into Log File', summary: 'Information written to log files can be of a sensitive nature and expose a weakness to an attacker.', name: 'CWE-532', payload: '{"cwe_id":"CWE-532","name":"Insertion of Sensitive Information into Log File","severity":"high"}'});
CREATE (:Atom:CweAtom {id: '01JCH0000CWE_89', org_id: 'org_acme', type: 'cwe', schema_version: 'atom.v1', source_system: 'mitre_cwe', confidence: 1.0, event_time: datetime('2026-01-01T00:00:00Z'), ingest_time: datetime('2026-01-01T00:00:00Z'), valid_from: datetime('2026-01-01T00:00:00Z'), title: 'CWE-89: SQL Injection', summary: 'Improper neutralization of special elements used in an SQL command.', name: 'CWE-89', payload: '{"cwe_id":"CWE-89","name":"SQL Injection","severity":"critical"}'});
CREATE (:Atom:CweAtom {id: '01JCH0000CWE_346', org_id: 'org_acme', type: 'cwe', schema_version: 'atom.v1', source_system: 'mitre_cwe', confidence: 1.0, event_time: datetime('2026-01-01T00:00:00Z'), ingest_time: datetime('2026-01-01T00:00:00Z'), valid_from: datetime('2026-01-01T00:00:00Z'), title: 'CWE-346: Origin Validation Error', summary: 'The software does not properly verify that the source of data or communication is valid.', name: 'CWE-346', payload: '{"cwe_id":"CWE-346","name":"Origin Validation Error","severity":"medium"}'});

// ============================================================================
// 16. EXTERNAL INTEL — CVE on pyjwt
// ============================================================================
CREATE (:Atom:ExternalIntelAtom {id: '01JCH0000INTEL_CVE1234', org_id: 'org_acme', type: 'external_intel', schema_version: 'atom.v1', source_system: 'nvd_extractor', confidence: 0.95, event_time: datetime('2026-03-01T00:00:00Z'), ingest_time: datetime('2026-03-01T00:00:01Z'), valid_from: datetime('2026-03-01T00:00:01Z'), title: 'CVE-2024-1234: PyJWT algorithm confusion vulnerability', summary: 'PyJWT versions before 2.8.1 are vulnerable to algorithm confusion attacks. An attacker can forge tokens by exploiting HMAC/RSA key confusion when asymmetric verification is expected.', name: 'CVE-2024-1234', severity: 'high', payload: '{"cve_id":"CVE-2024-1234","affected_package":"pyjwt","affected_versions":"<2.8.1","cvss":8.1,"severity":"high","vector":"CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:H/A:N"}'});

// ============================================================================
// 17. EXPLOITABILITY ATOM — EPSS score for CVE-2024-1234
// ============================================================================
CREATE (:Atom:ExploitabilityAtom {id: '01JCH0000EPSS_CVE1234', org_id: 'org_acme', type: 'exploitability', schema_version: 'atom.v1', source_system: 'epss_extractor', confidence: 0.90, event_time: datetime('2026-04-15T00:00:00Z'), ingest_time: datetime('2026-04-15T00:00:01Z'), valid_from: datetime('2026-04-15T00:00:01Z'), title: 'EPSS: CVE-2024-1234 exploitability 0.42', summary: 'EPSS model estimates 42% probability of exploitation in the next 30 days. Above 90th percentile of all scored CVEs.', payload: '{"cve_id":"CVE-2024-1234","epss_score":0.42,"percentile":0.91,"model_version":"2026-04-15"}'});

// ============================================================================
// 18. KNOWN EXPLOITED ATOM — CISA KEV entry
// ============================================================================
CREATE (:Atom:KnownExploitedAtom {id: '01JCH0000KEV_CVE1234', org_id: 'org_acme', type: 'known_exploited', schema_version: 'atom.v1', source_system: 'cisa_kev_extractor', confidence: 1.0, event_time: datetime('2026-04-20T00:00:00Z'), ingest_time: datetime('2026-04-20T00:00:01Z'), valid_from: datetime('2026-04-20T00:00:01Z'), title: 'CISA KEV: CVE-2024-1234 actively exploited', summary: 'CVE-2024-1234 added to CISA Known Exploited Vulnerabilities catalog. Federal agencies must remediate by 2026-05-20.', payload: '{"cve_id":"CVE-2024-1234","date_added":"2026-04-20","due_date":"2026-05-20","vendor":"PyJWT","product":"pyjwt","known_ransomware_use":false}'});

// ============================================================================
// 19. POLICIES — 3 org policies
// ============================================================================
CREATE (:Atom:PolicyAtom {id: '01JCH0000POL_PII', org_id: 'org_acme', type: 'policy', schema_version: 'atom.v1', source_system: 'governance_extractor', confidence: 1.0, event_time: datetime('2026-04-01T00:00:00Z'), ingest_time: datetime('2026-04-01T00:00:00Z'), valid_from: datetime('2026-04-01T00:00:00Z'), title: 'pii-handling-policy', summary: 'PII must never appear in application logs, error messages, or telemetry. All log outputs must pass through sanitization. Violation blocks merge.', scope_paths_json: '["services/"]', payload: '{"policy_id":"pii-handling-policy","severity":"critical","scope":"all_services","enforcement":"block","compliance":["SOC2","GDPR"]}'});
CREATE (:Atom:PolicyAtom {id: '01JCH0000POL_REVIEW', org_id: 'org_acme', type: 'policy', schema_version: 'atom.v1', source_system: 'governance_extractor', confidence: 1.0, event_time: datetime('2026-04-01T00:00:00Z'), ingest_time: datetime('2026-04-01T00:00:00Z'), valid_from: datetime('2026-04-01T00:00:00Z'), title: 'code-review-policy', summary: 'All PRs require at least one human approval. Critical-tier services require two approvals including security review. Violation triggers warning.', scope_paths_json: '["services/"]', payload: '{"policy_id":"code-review-policy","severity":"high","scope":"all_services","enforcement":"warn","min_approvals":1,"critical_min_approvals":2}'});
CREATE (:Atom:PolicyAtom {id: '01JCH0000POL_DEPSCAN', org_id: 'org_acme', type: 'policy', schema_version: 'atom.v1', source_system: 'governance_extractor', confidence: 1.0, event_time: datetime('2026-04-01T00:00:00Z'), ingest_time: datetime('2026-04-01T00:00:00Z'), valid_from: datetime('2026-04-01T00:00:00Z'), title: 'dependency-scan-policy', summary: 'All dependencies must be scanned for known CVEs. CISA KEV entries or CVSS >= 9.0 block merge. High-severity CVEs produce warnings.', scope_paths_json: '["requirements.txt","pyproject.toml"]', payload: '{"policy_id":"dependency-scan-policy","severity":"critical","scope":"all_services","enforcement":"block","block_threshold":"cvss>=9.0 OR cisa_kev"}'});

// ============================================================================
// 20. COMPLIANCE FRAMEWORK
// ============================================================================
CREATE (:Atom:ComplianceFrameworkAtom {id: '01JCH0000COMP_SOC2', org_id: 'org_acme', type: 'compliance_framework', schema_version: 'atom.v1', source_system: 'governance_extractor', confidence: 1.0, event_time: datetime('2026-04-01T00:00:00Z'), ingest_time: datetime('2026-04-01T00:00:00Z'), valid_from: datetime('2026-04-01T00:00:00Z'), title: 'SOC2 Type II', summary: 'SOC2 Type II compliance framework — covers security, availability, confidentiality. Annual audit cycle.', payload: '{"framework_id":"SOC2","type":"Type II","controls":["CC6.1","CC6.6","CC7.2","CC8.1"],"audit_cycle":"annual","last_audit":"2025-11-15"}'});

// ============================================================================
// 21. GOVERNANCE TRACE ATOMS — 4 policy verdicts
// ============================================================================
CREATE (:Atom:GovernanceTraceAtom {id: '01JCH0000GOV_142_PASS', org_id: 'org_acme', type: 'governance_trace', schema_version: 'atom.v1', source_system: 'policy_engine', confidence: 0.95, change_id: '01JCH0000CHG_PR142', change_id_confidence: 1.0, event_time: datetime('2026-05-02T10:00:00Z'), ingest_time: datetime('2026-05-02T10:00:01Z'), valid_from: datetime('2026-05-02T10:00:01Z'), title: 'PASS: code-review-policy on PR #142', summary: 'PR #142 has 2 approvals including architecture review. Meets critical-tier service requirement.', verdict: 'pass', severity: 'low', repo: 'acme-corp/acme-payments', path: '', payload: '{"policy_id":"code-review-policy","verdict":"pass","pr_number":142,"approvals":2,"required":2}'});
CREATE (:Atom:GovernanceTraceAtom {id: '01JCH0000GOV_143_FAIL', org_id: 'org_acme', type: 'governance_trace', schema_version: 'atom.v1', source_system: 'policy_engine', confidence: 0.98, change_id: '01JCH0000CHG_PR143', change_id_confidence: 1.0, event_time: datetime('2026-05-04T15:30:00Z'), ingest_time: datetime('2026-05-04T15:30:01Z'), valid_from: datetime('2026-05-04T15:30:01Z'), title: 'FAIL: pii-handling-policy detected violation (pre-fix)', summary: 'Policy engine detected PII in logs before fix was applied. payment_gateway.py line 178 logs full request body containing card data.', verdict: 'flagged', severity: 'critical', repo: 'acme-corp/acme-payments', path: 'services/payment/payment_gateway.py', payload: '{"policy_id":"pii-handling-policy","verdict":"flagged","pr_number":143,"violation":"PII in logs","file":"services/payment/payment_gateway.py","line":178}'});
CREATE (:Atom:GovernanceTraceAtom {id: '01JCH0000GOV_144_WARN', org_id: 'org_acme', type: 'governance_trace', schema_version: 'atom.v1', source_system: 'policy_engine', confidence: 0.90, change_id: '01JCH0000CHG_PR144', change_id_confidence: 1.0, event_time: datetime('2026-05-08T12:30:00Z'), ingest_time: datetime('2026-05-08T12:30:01Z'), valid_from: datetime('2026-05-08T12:30:01Z'), title: 'WARN: code-review-policy — insufficient reviews on PR #144', summary: 'PR #144 modifies critical auth_middleware.py but has only 1 review with changes_requested status. Requires re-review.', verdict: 'flagged', severity: 'medium', repo: 'acme-corp/acme-payments', path: '', payload: '{"policy_id":"code-review-policy","verdict":"flagged","pr_number":144,"approvals":0,"required":2,"reason":"changes_requested pending"}'});
CREATE (:Atom:GovernanceTraceAtom {id: '01JCH0000GOV_145_PASS', org_id: 'org_acme', type: 'governance_trace', schema_version: 'atom.v1', source_system: 'policy_engine', confidence: 0.95, change_id: '01JCH0000CHG_PR145', change_id_confidence: 1.0, event_time: datetime('2026-05-11T11:00:00Z'), ingest_time: datetime('2026-05-11T11:00:01Z'), valid_from: datetime('2026-05-11T11:00:01Z'), title: 'PASS: All policies satisfied on PR #145', summary: 'PR #145 passes all governance checks: 2 approvals, no PII exposure, no CVE introductions, rate limiter has security sign-off.', verdict: 'pass', severity: 'low', repo: 'acme-corp/acme-payments', path: '', payload: '{"policy_id":"code-review-policy","verdict":"pass","pr_number":145,"approvals":2,"required":2}'});

// ============================================================================
// 22. ARCHITECTURE RULES — 2 rules
// ============================================================================
CREATE (:Atom:ArchitectureRuleAtom {id: '01JCH0000RULE_NOPII', org_id: 'org_acme', type: 'architecture_rule', schema_version: 'atom.v1', source_system: 'governance_extractor', confidence: 1.0, event_time: datetime('2026-04-01T00:00:00Z'), ingest_time: datetime('2026-04-01T00:00:00Z'), valid_from: datetime('2026-04-01T00:00:00Z'), title: 'no-pii-in-logs', summary: 'Architecture rule: no PII (card numbers, SSNs, emails) may be written to log outputs. Severity: error.', payload: '{"rule_id":"no-pii-in-logs","severity":"error","scope":"all_services","enforcement":"block","patterns":["card_number","ssn","email_in_log"]}'});
CREATE (:Atom:ArchitectureRuleAtom {id: '01JCH0000RULE_AUTH', org_id: 'org_acme', type: 'architecture_rule', schema_version: 'atom.v1', source_system: 'governance_extractor', confidence: 1.0, event_time: datetime('2026-04-01T00:00:00Z'), ingest_time: datetime('2026-04-01T00:00:00Z'), valid_from: datetime('2026-04-01T00:00:00Z'), title: 'require-auth-middleware', summary: 'Architecture rule: all public-facing service endpoints must use auth_middleware for JWT validation. Severity: warning.', payload: '{"rule_id":"require-auth-middleware","severity":"warning","scope":"services/gateway/,services/payment/","enforcement":"warn"}'});

// ============================================================================
// 23. INCIDENT — payment timeout
// ============================================================================
CREATE (:Atom:IncidentAtom {id: '01JCH0000INC_TIMEOUT', org_id: 'org_acme', type: 'incident', schema_version: 'atom.v1', source_system: 'incident_extractor', confidence: 1.0, event_time: datetime('2026-05-09T21:30:00Z'), ingest_time: datetime('2026-05-09T21:30:01Z'), valid_from: datetime('2026-05-09T21:30:01Z'), title: 'payment-timeout-incident', summary: 'Sev2 incident: API gateway overwhelmed by traffic spike (10x normal). Payment requests timing out for 23 minutes. Root cause: no rate limiting on public endpoints.', severity: 'sev2', repo: 'acme-corp/acme-payments', path: '', payload: '{"incident_id":"INC-2026-0042","severity":"sev2","duration_minutes":23,"impact":"payment_failures","root_cause":"no_rate_limiting","services_affected":["api-gateway","payment-service"],"resolved_by":"dave_jones","resolution":"emergency traffic shed + PR #145"}'});

// ============================================================================
// 24. AGENT ATOMS — 2 AI agents
// ============================================================================
CREATE (:Atom:AgentAtom {id: '01JCH0000AGENT_REVIEWER', org_id: 'org_acme', type: 'agent', schema_version: 'atom.v1', source_system: 'ide_extractor', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'ai-code-reviewer', summary: 'AI code review agent — analyzes PRs for security patterns, code quality, and best practices', payload: '{"agent_id":"ai-code-reviewer","kind":"reviewer","model":"gpt-4","human_in_the_loop":true}'});
CREATE (:Atom:AgentAtom {id: '01JCH0000AGENT_SCANNER', org_id: 'org_acme', type: 'agent', schema_version: 'atom.v1', source_system: 'ide_extractor', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'security-scanner', summary: 'Automated security scanner — SAST/DAST analysis, dependency CVE scanning, secret detection', payload: '{"agent_id":"security-scanner","kind":"scanner","tools":["semgrep","trivy","gitleaks"],"human_in_the_loop":false}'});

// ============================================================================
// 25. VERIFICATION ATOMS — human verification of agent actions
// ============================================================================
CREATE (:Atom:VerificationAtom {id: '01JCH0000VERIFY_142', org_id: 'org_acme', type: 'verification', schema_version: 'atom.v1', source_system: 'brain_assembler', confidence: 0.88, change_id: '01JCH0000CHG_PR142', change_id_confidence: 1.0, event_time: datetime('2026-05-02T11:00:00Z'), ingest_time: datetime('2026-05-02T11:00:01Z'), valid_from: datetime('2026-05-02T11:00:01Z'), title: 'Verification: AI review findings confirmed by frank_architect', summary: 'Human architect verified AI code reviewer findings on PR #142. Confirmed webhook retry logic is correct. Dismissed false positive on error handling.', payload: '{"verdict":"approve","score":0.88,"verifier":"frank_architect","agent":"ai-code-reviewer","proposed_action":"approve_pr","findings_confirmed":3,"findings_dismissed":1}'});
CREATE (:Atom:VerificationAtom {id: '01JCH0000VERIFY_143', org_id: 'org_acme', type: 'verification', schema_version: 'atom.v1', source_system: 'brain_assembler', confidence: 0.95, change_id: '01JCH0000CHG_PR143', change_id_confidence: 1.0, event_time: datetime('2026-05-04T18:00:00Z'), ingest_time: datetime('2026-05-04T18:00:01Z'), valid_from: datetime('2026-05-04T18:00:01Z'), title: 'Verification: security scanner PII detection confirmed', summary: 'Eve verified security scanner correctly identified PII leak. Confirmed all 4 PII patterns (card, CVV, email, SSN) are now sanitized in fix.', payload: '{"verdict":"approve","score":0.95,"verifier":"eve_security","agent":"security-scanner","proposed_action":"confirm_remediation","patterns_verified":4}'});

// ============================================================================
// 26. FEEDBACK ATOMS — developer ratings of brain suggestions
// ============================================================================
CREATE (:Atom:FeedbackAtom {id: '01JCH0000FB_ALICE', org_id: 'org_acme', type: 'feedback', schema_version: 'atom.v1', source_system: 'brain_api', confidence: 1.0, change_id: '01JCH0000CHG_PR142', change_id_confidence: 1.0, event_time: datetime('2026-05-03T12:00:00Z'), ingest_time: datetime('2026-05-03T12:00:01Z'), valid_from: datetime('2026-05-03T12:00:01Z'), title: 'alice_chen rated PR context helpful', summary: 'Alice rated brain PR context assembly as 4/5. Comment: "Stripe integration context was spot-on, saved me time explaining to reviewers."', payload: '{"rater":"alice_chen","rating":4,"max_rating":5,"target_type":"context_assembly","target_id":"01JCH0000CHG_PR142","comment":"Stripe integration context was spot-on"}'});
CREATE (:Atom:FeedbackAtom {id: '01JCH0000FB_BOB', org_id: 'org_acme', type: 'feedback', schema_version: 'atom.v1', source_system: 'brain_api', confidence: 1.0, change_id: '01JCH0000CHG_PR144', change_id_confidence: 1.0, event_time: datetime('2026-05-10T09:00:00Z'), ingest_time: datetime('2026-05-10T09:00:01Z'), valid_from: datetime('2026-05-10T09:00:01Z'), title: 'bob_kumar rated threat detection accurate', summary: 'Bob rated brain threat detection as 5/5. Comment: "Caught the SQL injection I missed in the tenant query. Great catch."', payload: '{"rater":"bob_kumar","rating":5,"max_rating":5,"target_type":"threat_detection","target_id":"01JCH0000THREAT_SQLI","comment":"Caught the SQL injection I missed in the tenant query"}'});

// ============================================================================
// 27. DATA STORE — payments database
// ============================================================================
CREATE (:Atom:DataStoreAtom {id: '01JCH0000DS_PAYMENTSDB', org_id: 'org_acme', type: 'data_store', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'payments-db', summary: 'PostgreSQL database storing payment transactions, customer records, and audit logs. Contains PII.', repo: 'acme-corp/acme-payments', path: '', payload: '{"kind":"postgres","contains_pii":true,"version":"15.4","tables":["transactions","customers","audit_log","tenants"],"encryption_at_rest":true}'});

// ============================================================================
// 28. TRUST BOUNDARY — public API boundary
// ============================================================================
CREATE (:Atom:TrustBoundaryAtom {id: '01JCH0000TB_PUBLICAPI', org_id: 'org_acme', type: 'trust_boundary', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, event_time: datetime('2026-04-30T09:00:00Z'), ingest_time: datetime('2026-04-30T09:00:00Z'), valid_from: datetime('2026-04-30T09:00:00Z'), title: 'public-api-boundary', summary: 'Network trust boundary between public internet and internal services. All traffic passes through api-gateway with auth + rate limiting.', payload: '{"kind":"network","ingress":"api-gateway","services_behind":["payment-service","user-service"],"controls":["jwt_auth","rate_limiting","waf"]}'});

// ============================================================================
// 29. IDE PROMPT — developer asking for help
// ============================================================================
CREATE (:Atom:IdePromptAtom {id: '01JCH0000IDE_ALICE', org_id: 'org_acme', type: 'ide_prompt', schema_version: 'atom.v1', source_system: 'ide_extractor', confidence: 1.0, change_id: '01JCH0000CHG_PR142', change_id_confidence: 0.8, event_time: datetime('2026-05-01T11:00:00Z'), ingest_time: datetime('2026-05-01T11:00:01Z'), valid_from: datetime('2026-05-01T11:00:01Z'), title: 'IDE: Help with payment_gateway.py webhook verification', summary: 'alice_chen asked IDE assistant for help implementing Stripe webhook signature verification in payment_gateway.py. Context: needed to validate webhook payloads.', repo: 'acme-corp/acme-payments', path: 'services/payment/payment_gateway.py', payload: '{"developer":"alice_chen","file":"services/payment/payment_gateway.py","prompt":"How do I verify Stripe webhook signatures in Python?","context":"implementing verify_webhook function"}'});

// ============================================================================
// ==================== RELATIONSHIPS / EDGES ================================
// ============================================================================

// -- Person → Team (MEMBER_OF) --
MATCH (p:PersonAtom {id:'01JCH0000PERSON_ALICE'}), (t:TeamAtom {id:'01JCH0000TEAM_PAYMENTS'}) CREATE (p)-[:OWNED_BY]->(t);
MATCH (p:PersonAtom {id:'01JCH0000PERSON_CAROL'}), (t:TeamAtom {id:'01JCH0000TEAM_PAYMENTS'}) CREATE (p)-[:OWNED_BY]->(t);
MATCH (p:PersonAtom {id:'01JCH0000PERSON_GRACE'}), (t:TeamAtom {id:'01JCH0000TEAM_PAYMENTS'}) CREATE (p)-[:OWNED_BY]->(t);
MATCH (p:PersonAtom {id:'01JCH0000PERSON_BOB'}), (t:TeamAtom {id:'01JCH0000TEAM_PLATFORM'}) CREATE (p)-[:OWNED_BY]->(t);
MATCH (p:PersonAtom {id:'01JCH0000PERSON_DAVE'}), (t:TeamAtom {id:'01JCH0000TEAM_PLATFORM'}) CREATE (p)-[:OWNED_BY]->(t);
MATCH (p:PersonAtom {id:'01JCH0000PERSON_EVE'}), (t:TeamAtom {id:'01JCH0000TEAM_PLATFORM'}) CREATE (p)-[:OWNED_BY]->(t);
MATCH (p:PersonAtom {id:'01JCH0000PERSON_FRANK'}), (t:TeamAtom {id:'01JCH0000TEAM_PLATFORM'}) CREATE (p)-[:OWNED_BY]->(t);

// -- Service → Team (OWNED_BY) --
MATCH (s:ServiceAtom {id:'01JCH0000SVC_PAYMENT'}), (t:TeamAtom {id:'01JCH0000TEAM_PAYMENTS'}) CREATE (s)-[:OWNED_BY]->(t);
MATCH (s:ServiceAtom {id:'01JCH0000SVC_USER'}), (t:TeamAtom {id:'01JCH0000TEAM_PLATFORM'}) CREATE (s)-[:OWNED_BY]->(t);
MATCH (s:ServiceAtom {id:'01JCH0000SVC_GATEWAY'}), (t:TeamAtom {id:'01JCH0000TEAM_PLATFORM'}) CREATE (s)-[:OWNED_BY]->(t);

// -- Code → Person (OWNED_BY) --
MATCH (c:CodeAtom {id:'01JCH0000CODE_PAYGW'}), (p:PersonAtom {id:'01JCH0000PERSON_ALICE'}) CREATE (c)-[:OWNED_BY]->(p);
MATCH (c:CodeAtom {id:'01JCH0000CODE_STRIPE'}), (p:PersonAtom {id:'01JCH0000PERSON_ALICE'}) CREATE (c)-[:OWNED_BY]->(p);
MATCH (c:CodeAtom {id:'01JCH0000CODE_AUTH'}), (p:PersonAtom {id:'01JCH0000PERSON_DAVE'}) CREATE (c)-[:OWNED_BY]->(p);
MATCH (c:CodeAtom {id:'01JCH0000CODE_USERSVC'}), (p:PersonAtom {id:'01JCH0000PERSON_BOB'}) CREATE (c)-[:OWNED_BY]->(p);
MATCH (c:CodeAtom {id:'01JCH0000CODE_RATE'}), (p:PersonAtom {id:'01JCH0000PERSON_DAVE'}) CREATE (c)-[:OWNED_BY]->(p);

// -- Service → Service (CALLS) --
MATCH (gw:ServiceAtom {id:'01JCH0000SVC_GATEWAY'}), (pay:ServiceAtom {id:'01JCH0000SVC_PAYMENT'}) CREATE (gw)-[:CALLS]->(pay);
MATCH (gw:ServiceAtom {id:'01JCH0000SVC_GATEWAY'}), (usr:ServiceAtom {id:'01JCH0000SVC_USER'}) CREATE (gw)-[:CALLS]->(usr);
MATCH (pay:ServiceAtom {id:'01JCH0000SVC_PAYMENT'}), (usr:ServiceAtom {id:'01JCH0000SVC_USER'}) CREATE (pay)-[:CALLS]->(usr);

// -- Function → Function (CALLS) --
MATCH (f1:FunctionAtom {id:'01JCH0000FN_PROCESSPAY'}), (f2:FunctionAtom {id:'01JCH0000FN_VALIDATE'}) CREATE (f1)-[:CALLS]->(f2);
MATCH (f1:FunctionAtom {id:'01JCH0000FN_PROCESSPAY'}), (f3:FunctionAtom {id:'01JCH0000FN_CUSTOMER'}) CREATE (f1)-[:CALLS]->(f3);
MATCH (f1:FunctionAtom {id:'01JCH0000FN_PROCESSPAY'}), (f5:FunctionAtom {id:'01JCH0000FN_SANITIZE'}) CREATE (f1)-[:CALLS]->(f5);

// -- Code → Dependency (IMPORTS) --
MATCH (c:CodeAtom {id:'01JCH0000CODE_PAYGW'}), (d:DependencyAtom {id:'01JCH0000DEP_STRIPE'}) CREATE (c)-[:IMPORTS]->(d);
MATCH (c:CodeAtom {id:'01JCH0000CODE_STRIPE'}), (d:DependencyAtom {id:'01JCH0000DEP_STRIPE'}) CREATE (c)-[:IMPORTS]->(d);
MATCH (c:CodeAtom {id:'01JCH0000CODE_PAYGW'}), (d:DependencyAtom {id:'01JCH0000DEP_FASTAPI'}) CREATE (c)-[:IMPORTS]->(d);
MATCH (c:CodeAtom {id:'01JCH0000CODE_AUTH'}), (d:DependencyAtom {id:'01JCH0000DEP_PYJWT'}) CREATE (c)-[:IMPORTS]->(d);
MATCH (c:CodeAtom {id:'01JCH0000CODE_USERSVC'}), (d:DependencyAtom {id:'01JCH0000DEP_SQLA'}) CREATE (c)-[:IMPORTS]->(d);
MATCH (c:CodeAtom {id:'01JCH0000CODE_RATE'}), (d:DependencyAtom {id:'01JCH0000DEP_FASTAPI'}) CREATE (c)-[:IMPORTS]->(d);

// -- Code → Function (DEFINES) --
MATCH (c:CodeAtom {id:'01JCH0000CODE_PAYGW'}), (f:FunctionAtom {id:'01JCH0000FN_PROCESSPAY'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'01JCH0000CODE_PAYGW'}), (f:FunctionAtom {id:'01JCH0000FN_SANITIZE'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'01JCH0000CODE_STRIPE'}), (f:FunctionAtom {id:'01JCH0000FN_VALIDATE'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'01JCH0000CODE_STRIPE'}), (f:FunctionAtom {id:'01JCH0000FN_CUSTOMER'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'01JCH0000CODE_RATE'}), (f:FunctionAtom {id:'01JCH0000FN_RATELIMIT'}) CREATE (c)-[:DEFINES]->(f);

// -- Threat → Code (DETECTED_IN) --
MATCH (t:ThreatAtom {id:'01JCH0000THREAT_PII'}), (c:CodeAtom {id:'01JCH0000CODE_PAYGW'}) CREATE (t)-[:DETECTED_IN]->(c);
MATCH (t:ThreatAtom {id:'01JCH0000THREAT_SQLI'}), (c:CodeAtom {id:'01JCH0000CODE_USERSVC'}) CREATE (t)-[:DETECTED_IN]->(c);
MATCH (t:ThreatAtom {id:'01JCH0000THREAT_BYPASS'}), (c:CodeAtom {id:'01JCH0000CODE_RATE'}) CREATE (t)-[:DETECTED_IN]->(c);

// -- Threat → CWE (MAPS_TO) --
MATCH (t:ThreatAtom {id:'01JCH0000THREAT_PII'}), (cwe:CweAtom {id:'01JCH0000CWE_532'}) CREATE (t)-[:MAPS_TO]->(cwe);
MATCH (t:ThreatAtom {id:'01JCH0000THREAT_SQLI'}), (cwe:CweAtom {id:'01JCH0000CWE_89'}) CREATE (t)-[:MAPS_TO]->(cwe);
MATCH (t:ThreatAtom {id:'01JCH0000THREAT_BYPASS'}), (cwe:CweAtom {id:'01JCH0000CWE_346'}) CREATE (t)-[:MAPS_TO]->(cwe);

// -- Change → Intent (HAS_INTENT) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (i:IntentAtom {id:'01JCH0000INTENT_142'}) CREATE (c)-[:HAS_INTENT]->(i);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR143'}), (i:IntentAtom {id:'01JCH0000INTENT_143'}) CREATE (c)-[:HAS_INTENT]->(i);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (i:IntentAtom {id:'01JCH0000INTENT_144'}) CREATE (c)-[:HAS_INTENT]->(i);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR145'}), (i:IntentAtom {id:'01JCH0000INTENT_145'}) CREATE (c)-[:HAS_INTENT]->(i);

// -- Change → Decision (HAS_DECISION) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (d:DecisionAtom {id:'01JCH0000DEC_STRIPE'}) CREATE (c)-[:HAS_DECISION]->(d);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (d:DecisionAtom {id:'01JCH0000DEC_TENANT'}) CREATE (c)-[:HAS_DECISION]->(d);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR145'}), (d:DecisionAtom {id:'01JCH0000DEC_RATELIMIT'}) CREATE (c)-[:HAS_DECISION]->(d);

// -- Change → Discussion (HAS_DISCUSSION) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (d:DiscussionAtom {id:'01JCH0000DISC_STRIPE'}) CREATE (c)-[:HAS_DISCUSSION]->(d);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR143'}), (d:DiscussionAtom {id:'01JCH0000DISC_PII'}) CREATE (c)-[:HAS_DISCUSSION]->(d);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (d:DiscussionAtom {id:'01JCH0000DISC_TENANT'}) CREATE (c)-[:HAS_DISCUSSION]->(d);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (d:DiscussionAtom {id:'01JCH0000DISC_REVIEW'}) CREATE (c)-[:HAS_DISCUSSION]->(d);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR145'}), (d:DiscussionAtom {id:'01JCH0000DISC_INCIDENT'}) CREATE (c)-[:HAS_DISCUSSION]->(d);

// -- Change → Review (HAS_REVIEW) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (r:ReviewAtom {id:'01JCH0000REV_142_FRANK'}) CREATE (c)-[:HAS_REVIEW]->(r);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR143'}), (r:ReviewAtom {id:'01JCH0000REV_143_EVE'}) CREATE (c)-[:HAS_REVIEW]->(r);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (r:ReviewAtom {id:'01JCH0000REV_144_FRANK'}) CREATE (c)-[:HAS_REVIEW]->(r);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR145'}), (r:ReviewAtom {id:'01JCH0000REV_145_EVE'}) CREATE (c)-[:HAS_REVIEW]->(r);

// -- Change → Merge (HAS_DECISION used as merge signal, same as seed pattern) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (m:MergeAtom {id:'01JCH0000MERGE_142'}) CREATE (c)-[:HAS_DECISION]->(m);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR143'}), (m:MergeAtom {id:'01JCH0000MERGE_143'}) CREATE (c)-[:HAS_DECISION]->(m);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR145'}), (m:MergeAtom {id:'01JCH0000MERGE_145'}) CREATE (c)-[:HAS_DECISION]->(m);

// -- Change → Threat (INTRODUCES_RISK) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR143'}), (t:ThreatAtom {id:'01JCH0000THREAT_PII'}) CREATE (c)-[:INTRODUCES_RISK]->(t);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (t:ThreatAtom {id:'01JCH0000THREAT_SQLI'}) CREATE (c)-[:INTRODUCES_RISK]->(t);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR145'}), (t:ThreatAtom {id:'01JCH0000THREAT_BYPASS'}) CREATE (c)-[:INTRODUCES_RISK]->(t);

// -- Change → Verification (HAS_VERIFICATION) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (v:VerificationAtom {id:'01JCH0000VERIFY_142'}) CREATE (c)-[:HAS_VERIFICATION]->(v);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR143'}), (v:VerificationAtom {id:'01JCH0000VERIFY_143'}) CREATE (c)-[:HAS_VERIFICATION]->(v);

// -- Change → GovernanceTrace (HAS_PLAN_CHECK) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (g:GovernanceTraceAtom {id:'01JCH0000GOV_142_PASS'}) CREATE (c)-[:HAS_PLAN_CHECK]->(g);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR143'}), (g:GovernanceTraceAtom {id:'01JCH0000GOV_143_FAIL'}) CREATE (c)-[:HAS_PLAN_CHECK]->(g);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (g:GovernanceTraceAtom {id:'01JCH0000GOV_144_WARN'}) CREATE (c)-[:HAS_PLAN_CHECK]->(g);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR145'}), (g:GovernanceTraceAtom {id:'01JCH0000GOV_145_PASS'}) CREATE (c)-[:HAS_PLAN_CHECK]->(g);

// -- Change → Code (INCLUDES_CODE) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (code:CodeAtom {id:'01JCH0000CODE_PAYGW'}) CREATE (c)-[:INCLUDES_CODE]->(code);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (code:CodeAtom {id:'01JCH0000CODE_STRIPE'}) CREATE (c)-[:INCLUDES_CODE]->(code);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR143'}), (code:CodeAtom {id:'01JCH0000CODE_PAYGW'}) CREATE (c)-[:INCLUDES_CODE]->(code);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (code:CodeAtom {id:'01JCH0000CODE_USERSVC'}) CREATE (c)-[:INCLUDES_CODE]->(code);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (code:CodeAtom {id:'01JCH0000CODE_AUTH'}) CREATE (c)-[:INCLUDES_CODE]->(code);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR145'}), (code:CodeAtom {id:'01JCH0000CODE_RATE'}) CREATE (c)-[:INCLUDES_CODE]->(code);

// -- Change → Dependency (INCLUDES_DEPENDENCY) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (d:DependencyAtom {id:'01JCH0000DEP_STRIPE'}) CREATE (c)-[:INCLUDES_DEPENDENCY]->(d);

// -- Change → Repo (BELONGS_TO) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (r:RepoAtom {id:'01JCH0000REPO_ACME'}) CREATE (c)-[:BELONGS_TO]->(r);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR143'}), (r:RepoAtom {id:'01JCH0000REPO_ACME'}) CREATE (c)-[:BELONGS_TO]->(r);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (r:RepoAtom {id:'01JCH0000REPO_ACME'}) CREATE (c)-[:BELONGS_TO]->(r);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR145'}), (r:RepoAtom {id:'01JCH0000REPO_ACME'}) CREATE (c)-[:BELONGS_TO]->(r);

// -- Change → Incident (CAUSED_INCIDENT) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR145'}), (inc:IncidentAtom {id:'01JCH0000INC_TIMEOUT'}) CREATE (c)-[:CAUSED_INCIDENT]->(inc);

// -- GovernanceTrace → Policy (CONFORMS_TO) --
MATCH (g:GovernanceTraceAtom {id:'01JCH0000GOV_142_PASS'}), (p:PolicyAtom {id:'01JCH0000POL_REVIEW'}) CREATE (g)-[:CONFORMS_TO]->(p);
MATCH (g:GovernanceTraceAtom {id:'01JCH0000GOV_143_FAIL'}), (p:PolicyAtom {id:'01JCH0000POL_PII'}) CREATE (g)-[:CONFORMS_TO]->(p);
MATCH (g:GovernanceTraceAtom {id:'01JCH0000GOV_144_WARN'}), (p:PolicyAtom {id:'01JCH0000POL_REVIEW'}) CREATE (g)-[:CONFORMS_TO]->(p);
MATCH (g:GovernanceTraceAtom {id:'01JCH0000GOV_145_PASS'}), (p:PolicyAtom {id:'01JCH0000POL_REVIEW'}) CREATE (g)-[:CONFORMS_TO]->(p);

// -- Policy → Service (APPLIES_TO) --
MATCH (p:PolicyAtom {id:'01JCH0000POL_PII'}), (s:ServiceAtom {id:'01JCH0000SVC_PAYMENT'}) CREATE (p)-[:APPLIES_TO]->(s);
MATCH (p:PolicyAtom {id:'01JCH0000POL_PII'}), (s:ServiceAtom {id:'01JCH0000SVC_USER'}) CREATE (p)-[:APPLIES_TO]->(s);
MATCH (p:PolicyAtom {id:'01JCH0000POL_REVIEW'}), (s:ServiceAtom {id:'01JCH0000SVC_PAYMENT'}) CREATE (p)-[:APPLIES_TO]->(s);
MATCH (p:PolicyAtom {id:'01JCH0000POL_REVIEW'}), (s:ServiceAtom {id:'01JCH0000SVC_GATEWAY'}) CREATE (p)-[:APPLIES_TO]->(s);
MATCH (p:PolicyAtom {id:'01JCH0000POL_REVIEW'}), (s:ServiceAtom {id:'01JCH0000SVC_USER'}) CREATE (p)-[:APPLIES_TO]->(s);
MATCH (p:PolicyAtom {id:'01JCH0000POL_DEPSCAN'}), (s:ServiceAtom {id:'01JCH0000SVC_PAYMENT'}) CREATE (p)-[:APPLIES_TO]->(s);
MATCH (p:PolicyAtom {id:'01JCH0000POL_DEPSCAN'}), (s:ServiceAtom {id:'01JCH0000SVC_GATEWAY'}) CREATE (p)-[:APPLIES_TO]->(s);

// -- Review → Agent (PRODUCED_BY_AGENT) --
MATCH (r:ReviewAtom {id:'01JCH0000REV_142_FRANK'}), (a:AgentAtom {id:'01JCH0000AGENT_REVIEWER'}) CREATE (r)-[:PRODUCED_BY_AGENT]->(a);
MATCH (r:ReviewAtom {id:'01JCH0000REV_145_EVE'}), (a:AgentAtom {id:'01JCH0000AGENT_SCANNER'}) CREATE (r)-[:PRODUCED_BY_AGENT]->(a);

// -- Verification → Agent (PRODUCED_BY_AGENT) --
MATCH (v:VerificationAtom {id:'01JCH0000VERIFY_142'}), (a:AgentAtom {id:'01JCH0000AGENT_REVIEWER'}) CREATE (v)-[:PRODUCED_BY_AGENT]->(a);
MATCH (v:VerificationAtom {id:'01JCH0000VERIFY_143'}), (a:AgentAtom {id:'01JCH0000AGENT_SCANNER'}) CREATE (v)-[:PRODUCED_BY_AGENT]->(a);

// -- Feedback → Target (RATES) --
MATCH (fb:FeedbackAtom {id:'01JCH0000FB_ALICE'}), (c:ChangeAtom {id:'01JCH0000CHG_PR142'}) CREATE (fb)-[:RATES]->(c);
MATCH (fb:FeedbackAtom {id:'01JCH0000FB_BOB'}), (t:ThreatAtom {id:'01JCH0000THREAT_SQLI'}) CREATE (fb)-[:RATES]->(t);

// -- Dependency → ExternalIntel (INTRODUCES_RISK) --
MATCH (d:DependencyAtom {id:'01JCH0000DEP_PYJWT'}), (i:ExternalIntelAtom {id:'01JCH0000INTEL_CVE1234'}) CREATE (d)-[:INTRODUCES_RISK]->(i);

// -- ExternalIntel → Exploitability (MAPS_TO) --
MATCH (i:ExternalIntelAtom {id:'01JCH0000INTEL_CVE1234'}), (e:ExploitabilityAtom {id:'01JCH0000EPSS_CVE1234'}) CREATE (i)-[:MAPS_TO]->(e);

// -- ExternalIntel → KnownExploited (MAPS_TO) --
MATCH (i:ExternalIntelAtom {id:'01JCH0000INTEL_CVE1234'}), (k:KnownExploitedAtom {id:'01JCH0000KEV_CVE1234'}) CREATE (i)-[:MAPS_TO]->(k);

// -- Service → DataStore (CALLS) --
MATCH (s:ServiceAtom {id:'01JCH0000SVC_PAYMENT'}), (ds:DataStoreAtom {id:'01JCH0000DS_PAYMENTSDB'}) CREATE (s)-[:CALLS]->(ds);
MATCH (s:ServiceAtom {id:'01JCH0000SVC_USER'}), (ds:DataStoreAtom {id:'01JCH0000DS_PAYMENTSDB'}) CREATE (s)-[:CALLS]->(ds);

// -- Service → TrustBoundary (service sits behind boundary) --
MATCH (s:ServiceAtom {id:'01JCH0000SVC_GATEWAY'}), (tb:TrustBoundaryAtom {id:'01JCH0000TB_PUBLICAPI'}) CREATE (s)-[:CONFORMS_TO]->(tb);

// -- Code → ArchitectureRule (CONFORMS_TO / VIOLATES_RULE) --
MATCH (c:CodeAtom {id:'01JCH0000CODE_PAYGW'}), (r:ArchitectureRuleAtom {id:'01JCH0000RULE_NOPII'}) CREATE (c)-[:VIOLATES_RULE]->(r);
MATCH (c:CodeAtom {id:'01JCH0000CODE_AUTH'}), (r:ArchitectureRuleAtom {id:'01JCH0000RULE_AUTH'}) CREATE (c)-[:CONFORMS_TO]->(r);
MATCH (c:CodeAtom {id:'01JCH0000CODE_RATE'}), (r:ArchitectureRuleAtom {id:'01JCH0000RULE_AUTH'}) CREATE (c)-[:CONFORMS_TO]->(r);

// -- ComplianceFramework → Policy (referenced by) --
MATCH (cf:ComplianceFrameworkAtom {id:'01JCH0000COMP_SOC2'}), (p:PolicyAtom {id:'01JCH0000POL_PII'}) CREATE (cf)-[:APPLIES_TO]->(p);
MATCH (cf:ComplianceFrameworkAtom {id:'01JCH0000COMP_SOC2'}), (p:PolicyAtom {id:'01JCH0000POL_DEPSCAN'}) CREATE (cf)-[:APPLIES_TO]->(p);

// -- Change → Feedback (RATED_BY) --
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR142'}), (fb:FeedbackAtom {id:'01JCH0000FB_ALICE'}) CREATE (c)-[:RATED_BY]->(fb);
MATCH (c:ChangeAtom {id:'01JCH0000CHG_PR144'}), (fb:FeedbackAtom {id:'01JCH0000FB_BOB'}) CREATE (c)-[:RATED_BY]->(fb);

// ============================================================================
// DONE — Verification queries
// ============================================================================
// Node count:  MATCH (n {org_id: 'org_acme'}) RETURN labels(n)[1] AS type, count(*) ORDER BY count(*) DESC
// Edge count:  MATCH (n {org_id: 'org_acme'})-[r]-(m) RETURN type(r), count(*) ORDER BY count(*) DESC
// Change hub:  MATCH (c:ChangeAtom {org_id: 'org_acme'})-[r]-(n) RETURN c.title, type(r), labels(n)[1], count(*) ORDER BY c.title, count(*) DESC
// Full graph:  MATCH (n {org_id: 'org_acme'})-[r]->(m) RETURN n, r, m
