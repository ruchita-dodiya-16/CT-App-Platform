// ============================================================================
// Brain Demo Seed — PR #5 (jimil-ct/Test-repo)
// Mirrors what extractors + linkers would produce from the real PR webhook.
// Run in Neo4j Browser at http://localhost:7474
// ============================================================================

// ---------- 0. Cleanup any prior run of this seed ----------
MATCH (n {org_id: 1})
WHERE n.change_id = 'chg_demo_brain_full'
   OR n.id = 'chg_demo_brain_full'
   OR n.id STARTS WITH 'code_demo_'
   OR n.id STARTS WITH 'fn_demo_'
   OR n.id STARTS WITH 'imp_demo_'
   OR n.id STARTS WITH 'dep_demo_'
   OR n.id STARTS WITH 'threat_demo_'
   OR n.id STARTS WITH 'dec_demo_'
   OR n.id STARTS WITH 'rev_demo_'
   OR n.id STARTS WITH 'repo_demo_'
   OR n.id STARTS WITH 'person_demo_'
   OR n.id STARTS WITH 'policy_demo_'
   OR n.id STARTS WITH 'gov_trace_demo_'
   OR n.id STARTS WITH 'intent_demo_'
   OR n.id STARTS WITH 'verify_demo_'
   OR n.id STARTS WITH 'agent_demo_'
   OR n.id STARTS WITH 'cwe_demo_'
   OR n.id STARTS WITH 'intel_demo_'
DETACH DELETE n;

// ============================================================================
// 1. CHANGE ATOM — the PR's correlated change
// ============================================================================
CREATE (c:Atom:ChangeAtom {
  id: 'chg_demo_brain_full',
  org_id: 1,
  type: 'change',
  schema_version: 'atom.v1',
  source_system: 'change_correlator',
  detection_method: 'deterministic',
  confidence: 1.0,
  change_id: 'chg_demo_brain_full',
  change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'),
  ingest_time: datetime('2026-05-13T14:00:01Z'),
  valid_from: datetime('2026-05-13T14:00:01Z'),
  title: 'feat: add user authentication, payment processing, and API gateway services',
  summary: 'feat: add user authentication, payment processing, and API gateway services',
  evidence: 'PR #5 — authentication, payments, API gateway with 9 files, 16 dependencies',
  status: 'in_review',
  primary_owner: 'jimil-ct',
  readiness_band: 'blocked',
  repo: 'jimil-ct/Test-repo',
  path: '',
  files_json: '["requirements.txt","backend/services/auth/auth_service.py","backend/services/payment/payment_handler.py","backend/api/v1/routes/auth.py","backend/api/v1/routes/payments.py","backend/services/gateway/api_gateway.py","backend/utils/db.py","backend/utils/crypto.py","backend/utils/__init__.py"]',
  affected_services_json: '["auth-service","payment-service","api-gateway"]',
  affected_paths_json: '["backend/services/auth","backend/services/payment","backend/services/gateway","backend/api/v1/routes","backend/utils"]',
  scope_paths_json: '[]',
  known_cves_json: '[]',
  severity: 'high',
  payload: '{"title":"feat: add user authentication, payment processing, and API gateway services","status":"reviewing","origin":"github_pr","primary_owner":"jimil-ct","affected_services":["auth-service","payment-service","api-gateway"],"pr_number":5,"pr_url":"https://github.com/jimil-ct/Test-repo/pull/5","risk_count":8,"risk_count_critical":3,"decision_count":1,"feedback_count":0,"agent_action_count":0,"verification_count":2,"readiness_score":25,"readiness_band":"blocked","readiness_components":{"plan_check":0.0,"ci":0.0,"risk":0.18,"human_review":0.0,"precedent":0.6,"rollback":0.7,"antipattern":0.2,"service_crit":0.3,"agent_track":0.5},"readiness_weights_version":"prs_v2","readiness_confidence":0.62,"readiness_computed_at":"2026-05-13T14:05:00Z","last_event_at":"2026-05-13T14:10:00Z"}'
});

// ============================================================================
// 2. INTENT ATOM — the change intent
// ============================================================================
CREATE (i:Atom:IntentAtom {
  id: 'intent_demo_001',
  org_id: 1,
  type: 'intent',
  schema_version: 'atom.v1',
  source_system: 'change_correlator',
  detection_method: 'deterministic',
  confidence: 0.95,
  change_id: 'chg_demo_brain_full',
  change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'),
  ingest_time: datetime('2026-05-13T14:00:01Z'),
  valid_from: datetime('2026-05-13T14:00:01Z'),
  title: 'Add authentication, payment, and gateway backend services',
  summary: 'Implement core backend: JWT auth with session management, Stripe payment processing with refunds/webhooks, API gateway with rate limiting, shared DB and crypto utilities, plus Python dependency manifest.',
  evidence: 'PR #5 body + commit message analysis',
  repo: 'jimil-ct/Test-repo',
  path: '',
  payload: '{"scope":"backend services","modules":["auth","payment","gateway"],"languages":["python"]}'
});

// ============================================================================
// 3. DECISION ATOM — PR opened
// ============================================================================
CREATE (d:Atom:DecisionAtom {
  id: 'dec_demo_001',
  org_id: 1,
  type: 'decision',
  schema_version: 'atom.v1',
  source_system: 'github_extractor',
  detection_method: 'deterministic',
  confidence: 1.0,
  change_id: 'chg_demo_brain_full',
  change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'),
  ingest_time: datetime('2026-05-13T14:00:02Z'),
  valid_from: datetime('2026-05-13T14:00:02Z'),
  title: 'PR #5 opened: feat: add user authentication, payment processing, and API gateway services',
  summary: 'Pull request opened by jimil-ct on jimil-ct/Test-repo targeting main branch. 9 files changed, 488 additions.',
  evidence: 'pull_request.opened event',
  repo: 'jimil-ct/Test-repo',
  path: '',
  files_json: '["requirements.txt","backend/services/auth/auth_service.py","backend/services/payment/payment_handler.py","backend/api/v1/routes/auth.py","backend/api/v1/routes/payments.py","backend/services/gateway/api_gateway.py","backend/utils/db.py","backend/utils/crypto.py","backend/utils/__init__.py"]',
  payload: '{"pr_number":5,"pr_url":"https://github.com/jimil-ct/Test-repo/pull/5","author":"jimil-ct","base_branch":"main","head_branch":"feat/brain-full-demo-auth-payment","files_changed":9,"additions":488,"deletions":0,"repo":"jimil-ct/Test-repo"}'
});

// ============================================================================
// 4. REPO ATOM
// ============================================================================
CREATE (r:Atom:RepoAtom {
  id: 'repo_demo_test_repo',
  org_id: 1,
  type: 'repo',
  schema_version: 'atom.v1',
  source_system: 'code_extractor',
  confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'),
  ingest_time: datetime('2026-05-13T14:00:00Z'),
  valid_from: datetime('2026-05-13T14:00:00Z'),
  title: 'jimil-ct/Test-repo',
  summary: 'Test repository for Brain E2E validation',
  repo: 'jimil-ct/Test-repo',
  path: '',
  payload: '{"full_name":"jimil-ct/Test-repo","default_branch":"main","language":"Python"}'
});

// ============================================================================
// 5. CODE ATOMS — one per changed file
// ============================================================================
CREATE (c1:Atom:CodeAtom {
  id: 'code_demo_auth_service', org_id: 1, type: 'code', schema_version: 'atom.v1',
  source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:03Z'), valid_from: datetime('2026-05-13T14:00:03Z'),
  title: 'auth_service.py', summary: 'Authentication service with JWT management, SQL-based user lookup, MD5 hashing, session validation, password reset, RBAC permissions, and API key generation.',
  repo: 'jimil-ct/Test-repo', path: 'backend/services/auth/auth_service.py', payload: '{"language":"python","lines":80,"functions":["authenticate_user","validate_session","reset_password","get_user_permissions","generate_api_key"]}'
});
CREATE (c2:Atom:CodeAtom {
  id: 'code_demo_payment_handler', org_id: 1, type: 'code', schema_version: 'atom.v1',
  source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:03Z'), valid_from: datetime('2026-05-13T14:00:03Z'),
  title: 'payment_handler.py', summary: 'Payment processing with Stripe API, refund handling, YAML config loading, tax calculation via subprocess, webhook signature verification, pickle-based cart restore, and SQL transaction logging.',
  repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"language":"python","lines":95,"functions":["process_payment","process_refund","load_pricing_config","calculate_tax","verify_webhook_signature","restore_cart_session","_record_transaction","export_transactions"]}'
});
CREATE (c3:Atom:CodeAtom {
  id: 'code_demo_auth_routes', org_id: 1, type: 'code', schema_version: 'atom.v1',
  source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:03Z'), valid_from: datetime('2026-05-13T14:00:03Z'),
  title: 'auth.py routes', summary: 'Flask REST endpoints for login, token validation, token refresh, password reset, user permissions, and API key generation.',
  repo: 'jimil-ct/Test-repo', path: 'backend/api/v1/routes/auth.py', payload: '{"language":"python","lines":92,"functions":["login","validate","refresh_token","password_reset","permissions","create_api_key"]}'
});
CREATE (c4:Atom:CodeAtom {
  id: 'code_demo_payment_routes', org_id: 1, type: 'code', schema_version: 'atom.v1',
  source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:03Z'), valid_from: datetime('2026-05-13T14:00:03Z'),
  title: 'payments.py routes', summary: 'Flask REST endpoints for charge, refund, webhook handling, tax calculation, transaction export, pricing config, and cart restoration.',
  repo: 'jimil-ct/Test-repo', path: 'backend/api/v1/routes/payments.py', payload: '{"language":"python","lines":88,"functions":["charge","refund","webhook","tax","export","pricing","restore_cart"]}'
});
CREATE (c5:Atom:CodeAtom {
  id: 'code_demo_gateway', org_id: 1, type: 'code', schema_version: 'atom.v1',
  source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:03Z'), valid_from: datetime('2026-05-13T14:00:03Z'),
  title: 'api_gateway.py', summary: 'API gateway with IP-based rate limiting, upstream service proxying, health checks, token validation, and request metrics logging with SQL.',
  repo: 'jimil-ct/Test-repo', path: 'backend/services/gateway/api_gateway.py', payload: '{"language":"python","lines":75,"functions":["rate_limit","proxy_request","check_service_health","validate_gateway_token","log_request_metrics"]}'
});
CREATE (c6:Atom:CodeAtom {
  id: 'code_demo_db', org_id: 1, type: 'code', schema_version: 'atom.v1',
  source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:03Z'), valid_from: datetime('2026-05-13T14:00:03Z'),
  title: 'db.py', summary: 'Database connection pool using SQLAlchemy with hardcoded fallback credentials in connection string.',
  repo: 'jimil-ct/Test-repo', path: 'backend/utils/db.py', payload: '{"language":"python","lines":18,"functions":["get_db_session"]}'
});
CREATE (c7:Atom:CodeAtom {
  id: 'code_demo_crypto', org_id: 1, type: 'code', schema_version: 'atom.v1',
  source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:03Z'), valid_from: datetime('2026-05-13T14:00:03Z'),
  title: 'crypto.py', summary: 'Fernet symmetric encryption helpers for token encrypt/decrypt and secure random generation.',
  repo: 'jimil-ct/Test-repo', path: 'backend/utils/crypto.py', payload: '{"language":"python","lines":22,"functions":["encrypt_token","decrypt_token","generate_secure_random"]}'
});
CREATE (c8:Atom:CodeAtom {
  id: 'code_demo_requirements', org_id: 1, type: 'code', schema_version: 'atom.v1',
  source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0,
  event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:03Z'), valid_from: datetime('2026-05-13T14:00:03Z'),
  title: 'requirements.txt', summary: 'Python dependency manifest with 16 packages including Flask, SQLAlchemy, PyJWT, requests, cryptography, pyyaml, celery, redis, boto3.',
  repo: 'jimil-ct/Test-repo', path: 'requirements.txt', payload: '{"language":"text","lines":16}'
});

// ============================================================================
// 6. FUNCTION ATOMS — key functions from Python files
// ============================================================================
CREATE (:Atom:FunctionAtom {id: 'fn_demo_authenticate_user', org_id: 1, type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:04Z'), valid_from: datetime('2026-05-13T14:00:04Z'), title: 'authenticate_user', summary: 'Validates user credentials via raw SQL query and returns JWT token. Uses f-string SQL injection and MD5 password hashing.', repo: 'jimil-ct/Test-repo', path: 'backend/services/auth/auth_service.py', payload: '{"name":"authenticate_user","start_line":18,"end_line":43}'});
CREATE (:Atom:FunctionAtom {id: 'fn_demo_validate_session', org_id: 1, type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:04Z'), valid_from: datetime('2026-05-13T14:00:04Z'), title: 'validate_session', summary: 'Decodes and validates JWT session token.', repo: 'jimil-ct/Test-repo', path: 'backend/services/auth/auth_service.py', payload: '{"name":"validate_session","start_line":46,"end_line":54}'});
CREATE (:Atom:FunctionAtom {id: 'fn_demo_reset_password', org_id: 1, type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:04Z'), valid_from: datetime('2026-05-13T14:00:04Z'), title: 'reset_password', summary: 'Resets user password using MD5 hash and raw SQL UPDATE.', repo: 'jimil-ct/Test-repo', path: 'backend/services/auth/auth_service.py', payload: '{"name":"reset_password","start_line":57,"end_line":64}'});
CREATE (:Atom:FunctionAtom {id: 'fn_demo_process_payment', org_id: 1, type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:04Z'), valid_from: datetime('2026-05-13T14:00:04Z'), title: 'process_payment', summary: 'Charges customer via Stripe API with TLS verification disabled (verify=False).', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"name":"process_payment","start_line":20,"end_line":30}'});
CREATE (:Atom:FunctionAtom {id: 'fn_demo_load_pricing_config', org_id: 1, type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:04Z'), valid_from: datetime('2026-05-13T14:00:04Z'), title: 'load_pricing_config', summary: 'Loads YAML config using unsafe yaml.load() without SafeLoader.', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"name":"load_pricing_config","start_line":45,"end_line":48}'});
CREATE (:Atom:FunctionAtom {id: 'fn_demo_calculate_tax', org_id: 1, type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:04Z'), valid_from: datetime('2026-05-13T14:00:04Z'), title: 'calculate_tax', summary: 'Runs external tax calculator via subprocess.call with shell=True, accepting user-controlled region parameter.', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"name":"calculate_tax","start_line":51,"end_line":54}'});
CREATE (:Atom:FunctionAtom {id: 'fn_demo_restore_cart', org_id: 1, type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:04Z'), valid_from: datetime('2026-05-13T14:00:04Z'), title: 'restore_cart_session', summary: 'Deserializes cart session from raw bytes using pickle.loads — arbitrary code execution risk.', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"name":"restore_cart_session","start_line":63,"end_line":65}'});
CREATE (:Atom:FunctionAtom {id: 'fn_demo_proxy_request', org_id: 1, type: 'function', schema_version: 'atom.v1', source_system: 'code_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:04Z'), valid_from: datetime('2026-05-13T14:00:04Z'), title: 'proxy_request', summary: 'Forwards requests to upstream microservices with internal auth token.', repo: 'jimil-ct/Test-repo', path: 'backend/services/gateway/api_gateway.py', payload: '{"name":"proxy_request","start_line":36,"end_line":55}'});

// ============================================================================
// 7. DEPENDENCY ATOMS — from requirements.txt
// ============================================================================
CREATE (:Atom:DependencyAtom {id: 'dep_demo_flask', org_id: 1, type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:05Z'), valid_from: datetime('2026-05-13T14:00:05Z'), name: 'Flask', version: '3.1.0', ecosystem: 'pypi', title: 'Flask==3.1.0', summary: 'Flask web framework', repo: 'jimil-ct/Test-repo', path: 'requirements.txt', payload: '{"name":"Flask","version":"3.1.0","ecosystem":"pypi"}'});
CREATE (:Atom:DependencyAtom {id: 'dep_demo_sqlalchemy', org_id: 1, type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:05Z'), valid_from: datetime('2026-05-13T14:00:05Z'), name: 'SQLAlchemy', version: '2.0.36', ecosystem: 'pypi', title: 'SQLAlchemy==2.0.36', summary: 'SQL toolkit and ORM', repo: 'jimil-ct/Test-repo', path: 'requirements.txt', payload: '{"name":"SQLAlchemy","version":"2.0.36","ecosystem":"pypi"}'});
CREATE (:Atom:DependencyAtom {id: 'dep_demo_pyjwt', org_id: 1, type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:05Z'), valid_from: datetime('2026-05-13T14:00:05Z'), name: 'PyJWT', version: '2.10.1', ecosystem: 'pypi', title: 'PyJWT==2.10.1', summary: 'JSON Web Token implementation', repo: 'jimil-ct/Test-repo', path: 'requirements.txt', payload: '{"name":"PyJWT","version":"2.10.1","ecosystem":"pypi"}'});
CREATE (:Atom:DependencyAtom {id: 'dep_demo_requests', org_id: 1, type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:05Z'), valid_from: datetime('2026-05-13T14:00:05Z'), name: 'requests', version: '2.32.3', ecosystem: 'pypi', title: 'requests==2.32.3', summary: 'HTTP library for Python', repo: 'jimil-ct/Test-repo', path: 'requirements.txt', payload: '{"name":"requests","version":"2.32.3","ecosystem":"pypi"}'});
CREATE (:Atom:DependencyAtom {id: 'dep_demo_cryptography', org_id: 1, type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:05Z'), valid_from: datetime('2026-05-13T14:00:05Z'), name: 'cryptography', version: '44.0.0', ecosystem: 'pypi', title: 'cryptography==44.0.0', summary: 'Cryptographic recipes and primitives', repo: 'jimil-ct/Test-repo', path: 'requirements.txt', payload: '{"name":"cryptography","version":"44.0.0","ecosystem":"pypi"}'});
CREATE (:Atom:DependencyAtom {id: 'dep_demo_pyyaml', org_id: 1, type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:05Z'), valid_from: datetime('2026-05-13T14:00:05Z'), name: 'pyyaml', version: '6.0.2', ecosystem: 'pypi', title: 'pyyaml==6.0.2', summary: 'YAML parser and emitter', repo: 'jimil-ct/Test-repo', path: 'requirements.txt', payload: '{"name":"pyyaml","version":"6.0.2","ecosystem":"pypi"}'});
CREATE (:Atom:DependencyAtom {id: 'dep_demo_celery', org_id: 1, type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:05Z'), valid_from: datetime('2026-05-13T14:00:05Z'), name: 'celery', version: '5.4.0', ecosystem: 'pypi', title: 'celery==5.4.0', summary: 'Distributed task queue', repo: 'jimil-ct/Test-repo', path: 'requirements.txt', payload: '{"name":"celery","version":"5.4.0","ecosystem":"pypi"}'});
CREATE (:Atom:DependencyAtom {id: 'dep_demo_boto3', org_id: 1, type: 'dependency', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:05Z'), valid_from: datetime('2026-05-13T14:00:05Z'), name: 'boto3', version: '1.35.84', ecosystem: 'pypi', title: 'boto3==1.35.84', summary: 'AWS SDK for Python', repo: 'jimil-ct/Test-repo', path: 'requirements.txt', payload: '{"name":"boto3","version":"1.35.84","ecosystem":"pypi"}'});

// ============================================================================
// 8. THREAT ATOMS — security issues detected in diff
// ============================================================================
CREATE (:Atom:ThreatAtom {id: 'threat_demo_sqli_auth', org_id: 1, type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'regex_scan', confidence: 0.92, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:06Z'), valid_from: datetime('2026-05-13T14:00:06Z'), title: 'SQL Injection in authenticate_user', summary: 'f-string SQL query with unsanitized username and password parameters allows authentication bypass and data exfiltration.', severity: 'critical', repo: 'jimil-ct/Test-repo', path: 'backend/services/auth/auth_service.py', payload: '{"cwe_id":"CWE-89","affected_repo":"jimil-ct/Test-repo","affected_path":"backend/services/auth/auth_service.py","pattern":"sql_format_string","line":21,"snippet":"f\"SELECT * FROM users WHERE username = {username} AND password = {password}\""}'});
CREATE (:Atom:ThreatAtom {id: 'threat_demo_sqli_payment', org_id: 1, type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'regex_scan', confidence: 0.92, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:06Z'), valid_from: datetime('2026-05-13T14:00:06Z'), title: 'SQL Injection in _record_transaction', summary: 'f-string SQL INSERT with unsanitized order_id and charge_id allows transaction data manipulation.', severity: 'critical', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"cwe_id":"CWE-89","affected_repo":"jimil-ct/Test-repo","affected_path":"backend/services/payment/payment_handler.py","pattern":"sql_format_string","line":78}'});
CREATE (:Atom:ThreatAtom {id: 'threat_demo_sqli_gateway', org_id: 1, type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'regex_scan', confidence: 0.90, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:06Z'), valid_from: datetime('2026-05-13T14:00:06Z'), title: 'SQL Injection in log_request_metrics', summary: 'f-string SQL INSERT in gateway metrics logging with unsanitized service name and path.', severity: 'high', repo: 'jimil-ct/Test-repo', path: 'backend/services/gateway/api_gateway.py', payload: '{"cwe_id":"CWE-89","affected_repo":"jimil-ct/Test-repo","affected_path":"backend/services/gateway/api_gateway.py","pattern":"sql_format_string","line":72}'});
CREATE (:Atom:ThreatAtom {id: 'threat_demo_md5', org_id: 1, type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'regex_scan', confidence: 0.85, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:06Z'), valid_from: datetime('2026-05-13T14:00:06Z'), title: 'Weak hash: MD5 for password storage', summary: 'hashlib.md5 used for password hashing — cryptographically broken, allows rainbow table attacks.', severity: 'high', repo: 'jimil-ct/Test-repo', path: 'backend/services/auth/auth_service.py', payload: '{"cwe_id":"CWE-328","affected_repo":"jimil-ct/Test-repo","affected_path":"backend/services/auth/auth_service.py","pattern":"hashlib.md5","line":36}'});
CREATE (:Atom:ThreatAtom {id: 'threat_demo_verify_false', org_id: 1, type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'regex_scan', confidence: 0.88, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:06Z'), valid_from: datetime('2026-05-13T14:00:06Z'), title: 'TLS verification disabled', summary: 'requests.post with verify=False disables TLS certificate validation for Stripe API calls — allows MITM attacks on payment traffic.', severity: 'critical', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"cwe_id":"CWE-295","affected_repo":"jimil-ct/Test-repo","affected_path":"backend/services/payment/payment_handler.py","pattern":"verify=False","line":25}'});
CREATE (:Atom:ThreatAtom {id: 'threat_demo_subprocess', org_id: 1, type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'regex_scan', confidence: 0.90, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:06Z'), valid_from: datetime('2026-05-13T14:00:06Z'), title: 'Command injection via subprocess', summary: 'subprocess.call with shell=True and user-controlled region parameter enables OS command injection.', severity: 'critical', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"cwe_id":"CWE-78","affected_repo":"jimil-ct/Test-repo","affected_path":"backend/services/payment/payment_handler.py","pattern":"subprocess.*shell=True","line":53}'});
CREATE (:Atom:ThreatAtom {id: 'threat_demo_pickle', org_id: 1, type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'regex_scan', confidence: 0.93, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:06Z'), valid_from: datetime('2026-05-13T14:00:06Z'), title: 'Arbitrary code execution via pickle.loads', summary: 'pickle.loads on user-supplied session data allows arbitrary code execution — critical deserialization vulnerability.', severity: 'critical', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"cwe_id":"CWE-502","affected_repo":"jimil-ct/Test-repo","affected_path":"backend/services/payment/payment_handler.py","pattern":"pickle.load","line":64}'});
CREATE (:Atom:ThreatAtom {id: 'threat_demo_yaml', org_id: 1, type: 'threat', schema_version: 'atom.v1', source_system: 'github_extractor', detection_method: 'regex_scan', confidence: 0.88, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:06Z'), valid_from: datetime('2026-05-13T14:00:06Z'), title: 'Unsafe YAML deserialization', summary: 'yaml.load() without SafeLoader allows arbitrary Python object instantiation from YAML input.', severity: 'high', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"cwe_id":"CWE-502","affected_repo":"jimil-ct/Test-repo","affected_path":"backend/services/payment/payment_handler.py","pattern":"yaml.load","line":47}'});

// ============================================================================
// 9. CWE ATOMS — referenced by threats
// ============================================================================
CREATE (:Atom:CweAtom {id: 'cwe_demo_89', org_id: 0, type: 'cwe', schema_version: 'atom.v1', source_system: 'mitre_cwe', confidence: 1.0, event_time: datetime('2026-01-01T00:00:00Z'), ingest_time: datetime('2026-01-01T00:00:00Z'), valid_from: datetime('2026-01-01T00:00:00Z'), title: 'CWE-89: SQL Injection', summary: 'Improper neutralization of special elements used in an SQL command.', name: 'CWE-89', payload: '{"cwe_id":"CWE-89","name":"SQL Injection","severity":"critical"}'});
CREATE (:Atom:CweAtom {id: 'cwe_demo_78', org_id: 0, type: 'cwe', schema_version: 'atom.v1', source_system: 'mitre_cwe', confidence: 1.0, event_time: datetime('2026-01-01T00:00:00Z'), ingest_time: datetime('2026-01-01T00:00:00Z'), valid_from: datetime('2026-01-01T00:00:00Z'), title: 'CWE-78: OS Command Injection', summary: 'Improper neutralization of special elements used in an OS command.', name: 'CWE-78', payload: '{"cwe_id":"CWE-78","name":"OS Command Injection","severity":"critical"}'});
CREATE (:Atom:CweAtom {id: 'cwe_demo_502', org_id: 0, type: 'cwe', schema_version: 'atom.v1', source_system: 'mitre_cwe', confidence: 1.0, event_time: datetime('2026-01-01T00:00:00Z'), ingest_time: datetime('2026-01-01T00:00:00Z'), valid_from: datetime('2026-01-01T00:00:00Z'), title: 'CWE-502: Deserialization of Untrusted Data', summary: 'The application deserializes untrusted data without sufficiently verifying the result.', name: 'CWE-502', payload: '{"cwe_id":"CWE-502","name":"Deserialization of Untrusted Data","severity":"critical"}'});
CREATE (:Atom:CweAtom {id: 'cwe_demo_295', org_id: 0, type: 'cwe', schema_version: 'atom.v1', source_system: 'mitre_cwe', confidence: 1.0, event_time: datetime('2026-01-01T00:00:00Z'), ingest_time: datetime('2026-01-01T00:00:00Z'), valid_from: datetime('2026-01-01T00:00:00Z'), title: 'CWE-295: Improper Certificate Validation', summary: 'The application does not validate or incorrectly validates a certificate.', name: 'CWE-295', payload: '{"cwe_id":"CWE-295","name":"Improper Certificate Validation","severity":"high"}'});
CREATE (:Atom:CweAtom {id: 'cwe_demo_328', org_id: 0, type: 'cwe', schema_version: 'atom.v1', source_system: 'mitre_cwe', confidence: 1.0, event_time: datetime('2026-01-01T00:00:00Z'), ingest_time: datetime('2026-01-01T00:00:00Z'), valid_from: datetime('2026-01-01T00:00:00Z'), title: 'CWE-328: Use of Weak Hash', summary: 'The product uses a broken or risky cryptographic algorithm for password storage.', name: 'CWE-328', payload: '{"cwe_id":"CWE-328","name":"Use of Weak Hash","severity":"high"}'});

// ============================================================================
// 10. PERSON ATOMS — for ownership queries
// ============================================================================
CREATE (:Atom:PersonAtom {id: 'person_demo_jimil', org_id: 1, type: 'person', schema_version: 'atom.v1', source_system: 'ownership_linker', confidence: 1.0, event_time: datetime('2026-05-13T14:00:00Z'), ingest_time: datetime('2026-05-13T14:00:00Z'), valid_from: datetime('2026-05-13T14:00:00Z'), title: 'jimil-ct', summary: 'Developer — primary owner of auth, payment, and gateway services', payload: '{"handle":"jimil-ct","email":"jimil@cognitivtrust.com","team":"backend"}'});

// ============================================================================
// 11. POLICY ATOMS — org-wide policies
// ============================================================================
CREATE (:Atom:PolicyAtom {id: 'policy_demo_no_sqli', org_id: 1, type: 'policy', schema_version: 'atom.v1', source_system: 'governance_extractor', confidence: 1.0, event_time: datetime('2026-05-13T10:00:00Z'), ingest_time: datetime('2026-05-13T10:00:00Z'), valid_from: datetime('2026-05-13T10:00:00Z'), title: 'No raw SQL string formatting', summary: 'All database queries must use parameterized statements. Raw SQL with f-strings or .format() is prohibited.', scope_paths_json: '["backend/"]', payload: '{"policy_id":"no_sqli","severity":"critical","scope":"backend","enforcement":"block"}'});
CREATE (:Atom:PolicyAtom {id: 'policy_demo_tls_verify', org_id: 1, type: 'policy', schema_version: 'atom.v1', source_system: 'governance_extractor', confidence: 1.0, event_time: datetime('2026-05-13T10:00:00Z'), ingest_time: datetime('2026-05-13T10:00:00Z'), valid_from: datetime('2026-05-13T10:00:00Z'), title: 'TLS certificate verification required', summary: 'All outbound HTTPS requests must verify TLS certificates. verify=False is prohibited in production code.', scope_paths_json: '["backend/"]', payload: '{"policy_id":"tls_verify","severity":"high","scope":"backend","enforcement":"warn"}'});
CREATE (:Atom:PolicyAtom {id: 'policy_demo_no_pickle', org_id: 1, type: 'policy', schema_version: 'atom.v1', source_system: 'governance_extractor', confidence: 1.0, event_time: datetime('2026-05-13T10:00:00Z'), ingest_time: datetime('2026-05-13T10:00:00Z'), valid_from: datetime('2026-05-13T10:00:00Z'), title: 'No unsafe deserialization', summary: 'pickle.loads and yaml.load (without SafeLoader) are prohibited on user-supplied data.', scope_paths_json: '["backend/"]', payload: '{"policy_id":"no_pickle","severity":"critical","scope":"backend","enforcement":"block"}'});

// ============================================================================
// 12. GOVERNANCE TRACE ATOMS — policy evaluation verdicts
// ============================================================================
CREATE (:Atom:GovernanceTraceAtom {id: 'gov_trace_demo_sqli', org_id: 1, type: 'governance_trace', schema_version: 'atom.v1', source_system: 'policy_engine', confidence: 0.95, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:05:00Z'), ingest_time: datetime('2026-05-13T14:05:01Z'), valid_from: datetime('2026-05-13T14:05:01Z'), title: 'BLOCKED: SQL injection detected in auth_service.py', summary: 'Policy no_sqli flagged SQL injection in authenticate_user — f-string query with unsanitized user input.', verdict: 'flagged', severity: 'critical', repo: 'jimil-ct/Test-repo', path: 'backend/services/auth/auth_service.py', payload: '{"policy_id":"no_sqli","verdict":"flagged","severity":"critical","file":"backend/services/auth/auth_service.py","function":"authenticate_user","violation":"f-string SQL query"}'});
CREATE (:Atom:GovernanceTraceAtom {id: 'gov_trace_demo_tls', org_id: 1, type: 'governance_trace', schema_version: 'atom.v1', source_system: 'policy_engine', confidence: 0.90, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:05:00Z'), ingest_time: datetime('2026-05-13T14:05:01Z'), valid_from: datetime('2026-05-13T14:05:01Z'), title: 'WARNING: TLS verification disabled in payment_handler.py', summary: 'Policy tls_verify flagged verify=False in process_payment — Stripe API calls bypass certificate validation.', verdict: 'flagged', severity: 'high', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"policy_id":"tls_verify","verdict":"flagged","severity":"high","file":"backend/services/payment/payment_handler.py","function":"process_payment","violation":"verify=False"}'});
CREATE (:Atom:GovernanceTraceAtom {id: 'gov_trace_demo_pickle', org_id: 1, type: 'governance_trace', schema_version: 'atom.v1', source_system: 'policy_engine', confidence: 0.95, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:05:00Z'), ingest_time: datetime('2026-05-13T14:05:01Z'), valid_from: datetime('2026-05-13T14:05:01Z'), title: 'BLOCKED: Unsafe deserialization in payment_handler.py', summary: 'Policy no_pickle flagged pickle.loads on user-supplied session_data in restore_cart_session.', verdict: 'flagged', severity: 'critical', repo: 'jimil-ct/Test-repo', path: 'backend/services/payment/payment_handler.py', payload: '{"policy_id":"no_pickle","verdict":"flagged","severity":"critical","file":"backend/services/payment/payment_handler.py","function":"restore_cart_session","violation":"pickle.loads on user input"}'});

// ============================================================================
// 13. REVIEW ATOM — code review submitted
// ============================================================================
CREATE (:Atom:ReviewAtom {id: 'rev_demo_001', org_id: 1, type: 'review', schema_version: 'atom.v1', source_system: 'github_extractor', confidence: 1.0, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:10:00Z'), ingest_time: datetime('2026-05-13T14:10:01Z'), valid_from: datetime('2026-05-13T14:10:01Z'), title: 'Changes requested by security reviewer', summary: 'Reviewer flagged SQL injection patterns, disabled TLS verification, unsafe deserialization, and weak MD5 hashing. Requested parameterized queries, verify=True, safe YAML loader, and bcrypt for passwords.', repo: 'jimil-ct/Test-repo', payload: '{"reviewer":"security-bot","state":"changes_requested","pr_number":5}'});

// ============================================================================
// 14. VERIFICATION ATOMS — agent pre-action checks
// ============================================================================
CREATE (:Atom:VerificationAtom {id: 'verify_demo_001', org_id: 1, type: 'verification', schema_version: 'atom.v1', source_system: 'brain_assembler', confidence: 0.85, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:08:00Z'), ingest_time: datetime('2026-05-13T14:08:01Z'), valid_from: datetime('2026-05-13T14:08:01Z'), title: 'Verification: merge blocked — 5 critical risks unresolved', summary: 'Agent verify rejected merge action. 5 critical-severity threats remain unresolved: 3 SQL injections, 1 pickle deserialization, 1 command injection.', payload: '{"verdict":"deny","score":0.2,"agent":"merge-bot","proposed_action":"merge_pr","reasons":[{"type":"risk","id":"threat_demo_sqli_auth"},{"type":"risk","id":"threat_demo_pickle"},{"type":"risk","id":"threat_demo_subprocess"},{"type":"policy","id":"policy_demo_no_sqli"},{"type":"policy","id":"policy_demo_no_pickle"}]}'});
CREATE (:Atom:VerificationAtom {id: 'verify_demo_002', org_id: 1, type: 'verification', schema_version: 'atom.v1', source_system: 'brain_assembler', confidence: 0.80, change_id: 'chg_demo_brain_full', change_id_confidence: 1.0, event_time: datetime('2026-05-13T14:09:00Z'), ingest_time: datetime('2026-05-13T14:09:01Z'), valid_from: datetime('2026-05-13T14:09:01Z'), title: 'Verification: deploy blocked — policy violations', summary: 'Agent verify rejected deploy action. Active policy violations for no_sqli and no_pickle block deployment.', payload: '{"verdict":"deny","score":0.15,"agent":"deploy-bot","proposed_action":"deploy_staging","reasons":[{"type":"policy","id":"policy_demo_no_sqli"},{"type":"policy","id":"policy_demo_no_pickle"},{"type":"risk","id":"threat_demo_verify_false"}]}'});

// ============================================================================
// 15. AGENT ATOM — for PRODUCED_BY_AGENT edge
// ============================================================================
CREATE (:Atom:AgentAtom {id: 'agent_demo_merge_bot', org_id: 1, type: 'agent', schema_version: 'atom.v1', source_system: 'ide_extractor', confidence: 1.0, event_time: datetime('2026-05-13T14:08:00Z'), ingest_time: datetime('2026-05-13T14:08:00Z'), valid_from: datetime('2026-05-13T14:08:00Z'), title: 'merge-bot', summary: 'Automated merge agent', payload: '{"agent_id":"merge-bot","kind":"ci_bot","human_in_the_loop":false}'});

// ============================================================================
// 16. EXTERNAL INTEL — CVE matching a dependency
// ============================================================================
CREATE (:Atom:ExternalIntelAtom {id: 'intel_demo_cve_pyyaml', org_id: 0, type: 'external_intel', schema_version: 'atom.v1', source_system: 'nvd_extractor', confidence: 0.95, event_time: datetime('2026-03-15T00:00:00Z'), ingest_time: datetime('2026-03-15T00:00:00Z'), valid_from: datetime('2026-03-15T00:00:00Z'), title: 'CVE-2024-6446: PyYAML arbitrary code execution', summary: 'PyYAML versions before 6.0.2 allow arbitrary code execution via crafted YAML input when using yaml.load without SafeLoader.', name: 'CVE-2024-6446', severity: 'critical', payload: '{"cve_id":"CVE-2024-6446","affected_package":"pyyaml","affected_versions":"<6.0.2","cvss":9.8,"severity":"critical"}'});

// ============================================================================
// ==================== RELATIONSHIPS / EDGES ================================
// ============================================================================

// -- Change spine edges --
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (i:IntentAtom {id:'intent_demo_001'}) CREATE (c)-[:HAS_INTENT]->(i);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (d:DecisionAtom {id:'dec_demo_001'}) CREATE (c)-[:HAS_DECISION]->(d);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (r:ReviewAtom {id:'rev_demo_001'}) CREATE (c)-[:HAS_REVIEW]->(r);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (v:VerificationAtom {id:'verify_demo_001'}) CREATE (c)-[:HAS_VERIFICATION]->(v);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (v:VerificationAtom {id:'verify_demo_002'}) CREATE (c)-[:HAS_VERIFICATION]->(v);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (a:AgentAtom {id:'agent_demo_merge_bot'}) CREATE (c)-[:PRODUCED_BY_AGENT]->(a);

// -- Governance trace edges --
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (g:GovernanceTraceAtom {id:'gov_trace_demo_sqli'}) CREATE (c)-[:HAS_PLAN_CHECK]->(g);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (g:GovernanceTraceAtom {id:'gov_trace_demo_tls'}) CREATE (c)-[:HAS_PLAN_CHECK]->(g);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (g:GovernanceTraceAtom {id:'gov_trace_demo_pickle'}) CREATE (c)-[:HAS_PLAN_CHECK]->(g);

// -- Threat → Change (INTRODUCES_RISK) --
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (t:ThreatAtom {id:'threat_demo_sqli_auth'}) CREATE (c)-[:INTRODUCES_RISK]->(t);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (t:ThreatAtom {id:'threat_demo_sqli_payment'}) CREATE (c)-[:INTRODUCES_RISK]->(t);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (t:ThreatAtom {id:'threat_demo_sqli_gateway'}) CREATE (c)-[:INTRODUCES_RISK]->(t);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (t:ThreatAtom {id:'threat_demo_md5'}) CREATE (c)-[:INTRODUCES_RISK]->(t);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (t:ThreatAtom {id:'threat_demo_verify_false'}) CREATE (c)-[:INTRODUCES_RISK]->(t);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (t:ThreatAtom {id:'threat_demo_subprocess'}) CREATE (c)-[:INTRODUCES_RISK]->(t);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (t:ThreatAtom {id:'threat_demo_pickle'}) CREATE (c)-[:INTRODUCES_RISK]->(t);
MATCH (c:ChangeAtom {id:'chg_demo_brain_full'}), (t:ThreatAtom {id:'threat_demo_yaml'}) CREATE (c)-[:INTRODUCES_RISK]->(t);

// -- Threat → Code (DETECTED_IN) --
MATCH (t:ThreatAtom {id:'threat_demo_sqli_auth'}), (c:CodeAtom {id:'code_demo_auth_service'}) CREATE (t)-[:DETECTED_IN]->(c);
MATCH (t:ThreatAtom {id:'threat_demo_md5'}), (c:CodeAtom {id:'code_demo_auth_service'}) CREATE (t)-[:DETECTED_IN]->(c);
MATCH (t:ThreatAtom {id:'threat_demo_sqli_payment'}), (c:CodeAtom {id:'code_demo_payment_handler'}) CREATE (t)-[:DETECTED_IN]->(c);
MATCH (t:ThreatAtom {id:'threat_demo_verify_false'}), (c:CodeAtom {id:'code_demo_payment_handler'}) CREATE (t)-[:DETECTED_IN]->(c);
MATCH (t:ThreatAtom {id:'threat_demo_subprocess'}), (c:CodeAtom {id:'code_demo_payment_handler'}) CREATE (t)-[:DETECTED_IN]->(c);
MATCH (t:ThreatAtom {id:'threat_demo_pickle'}), (c:CodeAtom {id:'code_demo_payment_handler'}) CREATE (t)-[:DETECTED_IN]->(c);
MATCH (t:ThreatAtom {id:'threat_demo_yaml'}), (c:CodeAtom {id:'code_demo_payment_handler'}) CREATE (t)-[:DETECTED_IN]->(c);
MATCH (t:ThreatAtom {id:'threat_demo_sqli_gateway'}), (c:CodeAtom {id:'code_demo_gateway'}) CREATE (t)-[:DETECTED_IN]->(c);

// -- Threat → CWE (MAPS_TO) --
MATCH (t:ThreatAtom {id:'threat_demo_sqli_auth'}), (cwe:CweAtom {id:'cwe_demo_89'}) CREATE (t)-[:MAPS_TO]->(cwe);
MATCH (t:ThreatAtom {id:'threat_demo_sqli_payment'}), (cwe:CweAtom {id:'cwe_demo_89'}) CREATE (t)-[:MAPS_TO]->(cwe);
MATCH (t:ThreatAtom {id:'threat_demo_sqli_gateway'}), (cwe:CweAtom {id:'cwe_demo_89'}) CREATE (t)-[:MAPS_TO]->(cwe);
MATCH (t:ThreatAtom {id:'threat_demo_subprocess'}), (cwe:CweAtom {id:'cwe_demo_78'}) CREATE (t)-[:MAPS_TO]->(cwe);
MATCH (t:ThreatAtom {id:'threat_demo_pickle'}), (cwe:CweAtom {id:'cwe_demo_502'}) CREATE (t)-[:MAPS_TO]->(cwe);
MATCH (t:ThreatAtom {id:'threat_demo_yaml'}), (cwe:CweAtom {id:'cwe_demo_502'}) CREATE (t)-[:MAPS_TO]->(cwe);
MATCH (t:ThreatAtom {id:'threat_demo_verify_false'}), (cwe:CweAtom {id:'cwe_demo_295'}) CREATE (t)-[:MAPS_TO]->(cwe);
MATCH (t:ThreatAtom {id:'threat_demo_md5'}), (cwe:CweAtom {id:'cwe_demo_328'}) CREATE (t)-[:MAPS_TO]->(cwe);

// -- Code → Function (DEFINES) --
MATCH (c:CodeAtom {id:'code_demo_auth_service'}), (f:FunctionAtom {id:'fn_demo_authenticate_user'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'code_demo_auth_service'}), (f:FunctionAtom {id:'fn_demo_validate_session'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'code_demo_auth_service'}), (f:FunctionAtom {id:'fn_demo_reset_password'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'code_demo_payment_handler'}), (f:FunctionAtom {id:'fn_demo_process_payment'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'code_demo_payment_handler'}), (f:FunctionAtom {id:'fn_demo_load_pricing_config'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'code_demo_payment_handler'}), (f:FunctionAtom {id:'fn_demo_calculate_tax'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'code_demo_payment_handler'}), (f:FunctionAtom {id:'fn_demo_restore_cart'}) CREATE (c)-[:DEFINES]->(f);
MATCH (c:CodeAtom {id:'code_demo_gateway'}), (f:FunctionAtom {id:'fn_demo_proxy_request'}) CREATE (c)-[:DEFINES]->(f);

// -- Decision → Code (ADDRESSES) --
MATCH (d:DecisionAtom {id:'dec_demo_001'}), (c:CodeAtom {id:'code_demo_auth_service'}) CREATE (d)-[:ADDRESSES]->(c);
MATCH (d:DecisionAtom {id:'dec_demo_001'}), (c:CodeAtom {id:'code_demo_payment_handler'}) CREATE (d)-[:ADDRESSES]->(c);
MATCH (d:DecisionAtom {id:'dec_demo_001'}), (c:CodeAtom {id:'code_demo_auth_routes'}) CREATE (d)-[:ADDRESSES]->(c);
MATCH (d:DecisionAtom {id:'dec_demo_001'}), (c:CodeAtom {id:'code_demo_payment_routes'}) CREATE (d)-[:ADDRESSES]->(c);
MATCH (d:DecisionAtom {id:'dec_demo_001'}), (c:CodeAtom {id:'code_demo_gateway'}) CREATE (d)-[:ADDRESSES]->(c);
MATCH (d:DecisionAtom {id:'dec_demo_001'}), (c:CodeAtom {id:'code_demo_db'}) CREATE (d)-[:ADDRESSES]->(c);
MATCH (d:DecisionAtom {id:'dec_demo_001'}), (c:CodeAtom {id:'code_demo_crypto'}) CREATE (d)-[:ADDRESSES]->(c);

// -- Code → Person (OWNED_BY) --
MATCH (c:CodeAtom {id:'code_demo_auth_service'}), (p:PersonAtom {id:'person_demo_jimil'}) CREATE (c)-[:OWNED_BY]->(p);
MATCH (c:CodeAtom {id:'code_demo_payment_handler'}), (p:PersonAtom {id:'person_demo_jimil'}) CREATE (c)-[:OWNED_BY]->(p);
MATCH (c:CodeAtom {id:'code_demo_auth_routes'}), (p:PersonAtom {id:'person_demo_jimil'}) CREATE (c)-[:OWNED_BY]->(p);
MATCH (c:CodeAtom {id:'code_demo_payment_routes'}), (p:PersonAtom {id:'person_demo_jimil'}) CREATE (c)-[:OWNED_BY]->(p);
MATCH (c:CodeAtom {id:'code_demo_gateway'}), (p:PersonAtom {id:'person_demo_jimil'}) CREATE (c)-[:OWNED_BY]->(p);
MATCH (c:CodeAtom {id:'code_demo_db'}), (p:PersonAtom {id:'person_demo_jimil'}) CREATE (c)-[:OWNED_BY]->(p);
MATCH (c:CodeAtom {id:'code_demo_crypto'}), (p:PersonAtom {id:'person_demo_jimil'}) CREATE (c)-[:OWNED_BY]->(p);

// -- Policy → Code (APPLIES_TO) --
MATCH (p:PolicyAtom {id:'policy_demo_no_sqli'}), (c:CodeAtom {id:'code_demo_auth_service'}) CREATE (p)-[:APPLIES_TO]->(c);
MATCH (p:PolicyAtom {id:'policy_demo_no_sqli'}), (c:CodeAtom {id:'code_demo_payment_handler'}) CREATE (p)-[:APPLIES_TO]->(c);
MATCH (p:PolicyAtom {id:'policy_demo_no_sqli'}), (c:CodeAtom {id:'code_demo_gateway'}) CREATE (p)-[:APPLIES_TO]->(c);
MATCH (p:PolicyAtom {id:'policy_demo_tls_verify'}), (c:CodeAtom {id:'code_demo_payment_handler'}) CREATE (p)-[:APPLIES_TO]->(c);
MATCH (p:PolicyAtom {id:'policy_demo_no_pickle'}), (c:CodeAtom {id:'code_demo_payment_handler'}) CREATE (p)-[:APPLIES_TO]->(c);

// -- Dependency → ExternalIntel (INTRODUCES_RISK) --
MATCH (d:DependencyAtom {id:'dep_demo_pyyaml'}), (i:ExternalIntelAtom {id:'intel_demo_cve_pyyaml'}) CREATE (d)-[:INTRODUCES_RISK]->(i);

// -- Verification → Agent (PRODUCED_BY_AGENT) --
MATCH (v:VerificationAtom {id:'verify_demo_001'}), (a:AgentAtom {id:'agent_demo_merge_bot'}) CREATE (v)-[:PRODUCED_BY_AGENT]->(a);

// ============================================================================
// DONE — Verify
// ============================================================================
// Run: MATCH (n {change_id: 'chg_demo_brain_full'}) RETURN labels(n)[1] AS type, count(*) ORDER BY count DESC
// Run: MATCH (c:ChangeAtom {id:'chg_demo_brain_full'})-[r]-(n) RETURN type(r), labels(n)[1], count(*) ORDER BY count(*) DESC
