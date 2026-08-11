"""Seed Brain graph with realistic demo data for the brain-payment-api demo.

Writes directly to Neo4j (same approach as ingest_test_atoms.py) so the
data is immediately available without waiting for the Redpanda pipeline.

Atoms created:
  - SlackMessageAtom   (4 engineering team discussions)
  - PolicyAtom         (ADR-022 webhook HMAC, ADR-023 caching policy)
  - ThreatAtom         (2 known threats for the payment service)
  - PersonAtom         (code owner for payment/webhook files)
  - IncidentAtom       (May 2026 replay attack postmortem)
  - ChangeAtom         (links to GitHub PR #3)

Usage::

    python3 scripts/ingest_demo_data.py \\
        --neo4j-uri bolt://localhost:7687 \\
        --neo4j-pass "$NEO4J_PASS" \\
        --org-id 1

"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timezone

try:
    from neo4j import GraphDatabase
except ImportError:
    print("pip install 'neo4j>=5.0'", file=sys.stderr)
    raise

_LOG = logging.getLogger("ingest_demo_data")

ORG_ID = 1
REPO = "jimil-ct/brain-payment-api"
NOW = datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Atom definitions
# ---------------------------------------------------------------------------

SLACK_MESSAGES = [
    {
        "id": "slack_demo_001",
        "summary": "PSA: Stripe webhooks MUST verify HMAC — staging replay attack last month. Use stripe.Webhook.construct_event. ADR-022 now enforces this.",
        "text": "🚨 PSA for everyone shipping to payments: Stripe webhook events MUST be verified with HMAC (ADR-022). We had a replay attack in staging last month — someone replayed an old payment_intent.succeeded event and it double-credited an account. Always use stripe.Webhook.construct_event and never skip the Stripe-Signature check, even in dev. @jimil owns the oauth.py and webhook flows. If you're touching /webhooks/* routes, ping him first.",
        "channel": "dev-platform",
        "author": "sarah",
        "event_time": "2026-05-22T09:15:00+00:00",
    },
    {
        "id": "slack_demo_002",
        "summary": "Redis caching for product catalog is live — 5 min TTL, scope cache keys by user_id for anything user-specific.",
        "text": "FYI: we've enabled Redis caching for the product catalog in brain-payment-api (see CacheService). TTL is 5 minutes — don't cache anything that changes faster than that. One important gotcha: for user-specific data, scope your cache key by user_id. We had a cache poisoning issue in Q4 where user A got user B's invoice list. Key format: {resource}:{user_id}:{params_hash}. Docs in Notion.",
        "channel": "dev-platform",
        "author": "priya",
        "event_time": "2026-04-10T11:30:00+00:00",
    },
    {
        "id": "slack_demo_003",
        "summary": "Idempotency keys required for all payment mutations — double-charge postmortem fix, use X-Idempotency-Key header.",
        "text": "RFC-009 shipped: idempotency keys are now required for all payment mutations (create charge, refund, subscription changes). Use X-Idempotency-Key header — the gateway enforces it server-side now. Background: we had a double-charge bug last sprint because the refund endpoint didn't have idempotency. @jimil fixed it with stripe's built-in idempotency support. Postmortem in Linear #PAY-442.",
        "channel": "dev-backend",
        "author": "marcos",
        "event_time": "2026-03-18T14:45:00+00:00",
    },
    {
        "id": "slack_demo_004",
        "summary": "Code review reminder: org_id filter required on every database query — two multi-tenant data leaks caught this week.",
        "text": "Heads up: two PRs this week were caught in review for missing org_id on DB queries. This is a multi-tenant system — every query MUST filter by org_id server-side. Don't rely on the application layer to filter results. We're adding a lint rule for this. If you're adding a new DB query, triple-check it has `WHERE org_id = :org_id`. Both PRs were in the payments service. @jimil and @sarah are the reviewers to ping.",
        "channel": "dev-backend",
        "author": "jimil",
        "event_time": "2026-05-10T16:20:00+00:00",
    },
]

POLICY_ATOMS = [
    {
        "id": "policy_adr_022",
        "title": "ADR-022: Stripe webhook HMAC verification — mandatory",
        "text": """# ADR-022: Stripe webhook HMAC verification

## Status  Accepted 2026-05-23 (post-incident)

## Context
Staging environment had a replay attack on 2026-05-22. An attacker replayed
a valid payment_intent.succeeded event, causing a duplicate credit. Root cause:
the webhook handler did not verify the Stripe-Signature header.

## Decision
ALL Stripe webhook handlers MUST:
1. Verify the Stripe-Signature header using stripe.Webhook.construct_event
2. Return HTTP 400 immediately if the signature is missing or invalid
3. Never process the event payload before verification

## Banned patterns
- Skipping verify_stripe_signature() "for testing"
- Processing request.json directly without signature check
- Any route decorated @webhook_bp.route that doesn't call verify_stripe_signature first

## Owner  @jimil (payments team)
## Reference  Linear PAY-438, postmortem 2026-05-22""",
        "category": "security",
        "source": "adr",
        "event_time": "2026-05-23T10:00:00+00:00",
    },
    {
        "id": "policy_adr_023",
        "title": "ADR-023: Caching policy — TTL, key scoping, no PII",
        "text": """# ADR-023: Redis caching policy

## Status  Accepted 2026-04-10

## Decision
1. Maximum TTL for product data: 5 minutes
2. Cache keys for user-specific data MUST include user_id: {resource}:{user_id}:{params_hash}
3. Never cache PII (name, email, card details, billing address)
4. Use REDIS_CACHE_PREFIX env var to namespace keys per environment

## Rationale
Cache poisoning incident Q4 2025: user A received user B invoice list due to
missing user_id scoping in the cache key.

## Owner  @priya (infrastructure)""",
        "category": "data_handling",
        "source": "adr",
        "event_time": "2026-04-10T10:00:00+00:00",
    },
    {
        "id": "policy_adr_024",
        "title": "ADR-024: Idempotency keys required for all payment mutations",
        "text": """# ADR-024: Idempotency keys for payment mutations

## Status  Accepted 2026-03-18

## Decision
Every endpoint that creates or modifies a payment (charge, refund, subscription)
MUST accept and enforce an X-Idempotency-Key header. The gateway returns 400 if
the header is missing for payment mutation endpoints.

## Motivation
Double-charge bug postmortem Linear PAY-442: refund endpoint lacked idempotency,
causing duplicate refunds on network retry.

## Owner  @marcos (payments gateway)""",
        "category": "reliability",
        "source": "adr",
        "event_time": "2026-03-18T10:00:00+00:00",
    },
]

THREAT_ATOMS = [
    {
        "id": "threat_demo_001",
        "summary": "Stripe webhook replay attack — missing HMAC verification allows replaying old events",
        "description": "An attacker can replay valid Stripe webhook events if the Stripe-Signature header is not verified. Confirmed in staging 2026-05-22. Fixed by ADR-022.",
        "category": "replay_attack",
        "severity": "high",
        "repo": REPO,
        "file": "src/webhook.py",
        "status": "mitigated",
        "event_time": "2026-05-22T09:00:00+00:00",
    },
    {
        "id": "threat_demo_002",
        "summary": "Cache key collision — user-specific data returned to wrong user due to missing user_id scoping",
        "description": "Cache keys that don't include user_id can return one user's data to another. Confirmed in Q4 2025 incident. Fixed by ADR-023.",
        "category": "data_leak",
        "severity": "high",
        "repo": REPO,
        "file": "src/payment.py",
        "status": "mitigated",
        "event_time": "2025-12-10T14:00:00+00:00",
    },
]

INCIDENT_ATOMS = [
    {
        "id": "incident_demo_001",
        "summary": "PROD INCIDENT 2026-05-22: Stripe webhook replay attack in staging — missing signature verification",
        "description": "A replay attack exploited a missing Stripe-Signature verification in the webhook handler. An old payment_intent.succeeded event was replayed, causing a duplicate credit. Duration: 45 min. Impact: 3 affected accounts, $420 duplicate credits reversed. Root cause: webhook.py called request.json directly without verifying the Stripe-Signature header. Fix: ADR-022 now mandates stripe.Webhook.construct_event on all webhook routes. Owner: @jimil.",
        "severity": "high",
        "repo": REPO,
        "status": "resolved",
        "event_time": "2026-05-22T09:00:00+00:00",
    },
    {
        "id": "incident_demo_002",
        "summary": "PROD INCIDENT 2025-12-10: Cache poisoning — invoice list returned to wrong user",
        "description": "User A received User B's invoice list. Root cause: cache key was `invoices:{org_id}` without user_id scoping. Fix: ADR-023 now requires user_id in all user-specific cache keys.",
        "severity": "medium",
        "repo": REPO,
        "status": "resolved",
        "event_time": "2025-12-10T14:00:00+00:00",
    },
]

PERSON_ATOMS = [
    {
        "id": "person_jimil",
        "name": "Jimil Joshi",
        "email": "jimil@cognitivtrust.com",
        "github_login": "jimil-ct",
        "teams": ["payments", "auth", "platform"],
        "expertise_domains": ["stripe", "oauth", "webhooks", "flask", "payments"],
        "owns_paths": ["src/webhook.py", "src/oauth.py", "src/auth.py", "src/payment.py"],
        "summary": "Payments and auth lead — owns webhook.py, oauth.py, payment.py",
    },
    {
        "id": "person_priya",
        "name": "Priya Sharma",
        "email": "priya@cognitivtrust.com",
        "github_login": "priya-ct",
        "teams": ["infrastructure", "platform"],
        "expertise_domains": ["redis", "caching", "infrastructure", "docker"],
        "owns_paths": ["src/stripe_gateway.py"],
        "summary": "Infrastructure lead — owns caching and Stripe gateway integration",
    },
]

CHANGE_ATOMS = [
    {
        "id": "chg_webhook_pr3",
        "title": "feat: add Stripe webhook handler with HMAC signature verification",
        "summary": "PR #3 in brain-payment-api — adds /webhooks/stripe with mandatory HMAC verification per ADR-022.",
        "pr_number": 3,
        "repo": REPO,
        "branch": "feat/stripe-webhook-handler",
        "base_branch": "main",
        "author": "jimil-ct",
        "status": "open",
        "pr_url": "https://github.com/jimil-ct/brain-payment-api/pull/3",
        "event_time": NOW,
    }
]


# ---------------------------------------------------------------------------
# Cypher templates
# ---------------------------------------------------------------------------

_MERGE_SLACK = """
MERGE (a:Atom {id: $id})
ON CREATE SET a.created_at = datetime()
SET a.type           = 'slack_message',
    a:SlackMessageAtom,
    a.org_id         = $org_id,
    a.repo           = $repo,
    a.summary        = $summary,
    a.text           = $text,
    a.channel        = $channel,
    a.author         = $author,
    a.source_system  = 'slack',
    a.confidence     = 0.9,
    a.event_time     = datetime($event_time),
    a.ingest_time    = datetime(),
    a.schema_version = 1,
    a.atom_id        = $id
"""

_MERGE_POLICY = """
MERGE (a:Atom {id: $id})
ON CREATE SET a.created_at = datetime()
SET a.type           = 'policy',
    a:PolicyAtom,
    a.org_id         = $org_id,
    a.repo           = $repo,
    a.summary        = $title,
    a.title          = $title,
    a.text           = $text,
    a.category       = $category,
    a.source         = $source,
    a.source_system  = 'policy_engine',
    a.confidence     = 0.95,
    a.event_time     = datetime($event_time),
    a.ingest_time    = datetime(),
    a.schema_version = 1,
    a.atom_id        = $id
"""

_MERGE_THREAT = """
MERGE (a:Atom {id: $id})
ON CREATE SET a.created_at = datetime()
SET a.type           = 'threat',
    a:ThreatAtom,
    a.org_id         = $org_id,
    a.repo           = $repo,
    a.summary        = $summary,
    a.description    = $description,
    a.category       = $category,
    a.severity       = $severity,
    a.file           = $file,
    a.status         = $status,
    a.source_system  = 'security_analysis',
    a.confidence     = 0.88,
    a.event_time     = datetime($event_time),
    a.ingest_time    = datetime(),
    a.schema_version = 1,
    a.atom_id        = $id
"""

_MERGE_INCIDENT = """
MERGE (a:Atom {id: $id})
ON CREATE SET a.created_at = datetime()
SET a.type           = 'incident',
    a:IncidentAtom,
    a.org_id         = $org_id,
    a.repo           = $repo,
    a.summary        = $summary,
    a.description    = $description,
    a.severity       = $severity,
    a.status         = $status,
    a.source_system  = 'incident_management',
    a.confidence     = 0.95,
    a.event_time     = datetime($event_time),
    a.ingest_time    = datetime(),
    a.schema_version = 1,
    a.atom_id        = $id
"""

_MERGE_PERSON = """
MERGE (a:Atom {id: $id})
ON CREATE SET a.created_at = datetime()
SET a.type              = 'person',
    a:PersonAtom,
    a.org_id            = $org_id,
    a.name              = $name,
    a.email             = $email,
    a.github_login      = $github_login,
    a.teams_json        = $teams_json,
    a.expertise_json    = $expertise_json,
    a.owns_paths_json   = $owns_paths_json,
    a.summary           = $summary,
    a.source_system     = 'github',
    a.confidence        = 0.9,
    a.event_time        = datetime(),
    a.ingest_time       = datetime(),
    a.schema_version    = 1,
    a.atom_id           = $id
"""

_MERGE_CHANGE = """
MERGE (a:Atom {id: $id})
ON CREATE SET a.created_at = datetime()
SET a.type           = 'change',
    a:ChangeAtom,
    a.org_id         = $org_id,
    a.repo           = $repo,
    a.summary        = $summary,
    a.title          = $title,
    a.pr_number      = $pr_number,
    a.branch         = $branch,
    a.base_branch    = $base_branch,
    a.author         = $author,
    a.status         = $status,
    a.pr_url         = $pr_url,
    a.source_system  = 'github',
    a.confidence     = 0.95,
    a.event_time     = datetime($event_time),
    a.ingest_time    = datetime(),
    a.schema_version = 1,
    a.atom_id        = $id
"""


def ingest(driver, org_id: int) -> dict[str, int]:
    counts: dict[str, int] = {}

    with driver.session() as session:
        # Slack messages
        for msg in SLACK_MESSAGES:
            session.run(_MERGE_SLACK, id=msg["id"], org_id=org_id, repo=REPO,
                        summary=msg["summary"], text=msg["text"],
                        channel=msg["channel"], author=msg["author"],
                        event_time=msg["event_time"])
        counts["slack"] = len(SLACK_MESSAGES)
        _LOG.info("  slack messages: %d", counts["slack"])

        # Policy atoms
        for pol in POLICY_ATOMS:
            session.run(_MERGE_POLICY, id=pol["id"], org_id=org_id, repo=REPO,
                        title=pol["title"], text=pol["text"],
                        category=pol["category"], source=pol["source"],
                        event_time=pol["event_time"])
        counts["policies"] = len(POLICY_ATOMS)
        _LOG.info("  policy atoms:   %d", counts["policies"])

        # Threat atoms
        for threat in THREAT_ATOMS:
            session.run(_MERGE_THREAT, id=threat["id"], org_id=org_id, repo=REPO,
                        summary=threat["summary"], description=threat["description"],
                        category=threat["category"], severity=threat["severity"],
                        file=threat["file"], status=threat["status"],
                        event_time=threat["event_time"])
        counts["threats"] = len(THREAT_ATOMS)
        _LOG.info("  threat atoms:   %d", counts["threats"])

        # Incident atoms
        for inc in INCIDENT_ATOMS:
            session.run(_MERGE_INCIDENT, id=inc["id"], org_id=org_id, repo=REPO,
                        summary=inc["summary"], description=inc["description"],
                        severity=inc["severity"], status=inc["status"],
                        event_time=inc["event_time"])
        counts["incidents"] = len(INCIDENT_ATOMS)
        _LOG.info("  incident atoms: %d", counts["incidents"])

        # Person atoms
        import json as _json
        for person in PERSON_ATOMS:
            session.run(_MERGE_PERSON, id=person["id"], org_id=org_id,
                        name=person["name"], email=person["email"],
                        github_login=person["github_login"],
                        teams_json=_json.dumps(person["teams"]),
                        expertise_json=_json.dumps(person["expertise_domains"]),
                        owns_paths_json=_json.dumps(person["owns_paths"]),
                        summary=person["summary"])
        counts["people"] = len(PERSON_ATOMS)
        _LOG.info("  person atoms:   %d", counts["people"])

        # Change / PR atoms
        for chg in CHANGE_ATOMS:
            session.run(_MERGE_CHANGE, id=chg["id"], org_id=org_id, repo=REPO,
                        summary=chg["summary"], title=chg["title"],
                        pr_number=chg["pr_number"], branch=chg["branch"],
                        base_branch=chg["base_branch"], author=chg["author"],
                        status=chg["status"], pr_url=chg["pr_url"],
                        event_time=chg["event_time"])
        counts["changes"] = len(CHANGE_ATOMS)
        _LOG.info("  change atoms:   %d", counts["changes"])

    return counts


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--org-id", type=int, default=1)
    p.add_argument("--neo4j-uri", default="bolt://localhost:7687")
    p.add_argument("--neo4j-user", default="neo4j")
    p.add_argument("--neo4j-pass", required=True)
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
    )

    started = time.perf_counter()
    driver = GraphDatabase.driver(args.neo4j_uri, auth=(args.neo4j_user, args.neo4j_pass))
    try:
        counts = ingest(driver, args.org_id)
    finally:
        driver.close()

    elapsed = time.perf_counter() - started
    total = sum(counts.values())
    _LOG.info("done — %d atoms in %.2fs: %s", total, elapsed, counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
