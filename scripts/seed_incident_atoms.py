"""Seed realistic IncidentAtoms / PostmortemAtoms into Brain Neo4j.

Today the ``recent_incidents`` bucket in the ``ide_guidance`` strategy is
always empty because nothing ingests incidents — there is no source
system wired to PagerDuty / Statuspage / postmortems yet. This script
seeds a small set of *realistic* incident atoms covering the demo
repos (brain-payment-api, brain-auth-service, brain-demo-platform) so
the bucket lights up end-to-end and the agent's brief becomes
"we had INC-002 in this area 9 days ago, root cause was X — don't
recreate that failure mode."

Idempotent: re-runs ``MERGE`` on the deterministic atom id so calling
the script repeatedly is safe. Each incident is timestamped at
``now - N days`` so ``days_ago`` rendering stays sensible across days.

Usage::

    python3 scripts/seed_incident_atoms.py \\
        --org-id 1 \\
        --neo4j-uri bolt://localhost:7687 \\
        --neo4j-pass "$NEO4J_PASS"
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

try:
    from neo4j import GraphDatabase
except ImportError:  # pragma: no cover
    print("neo4j driver not installed. Run: pip install 'neo4j>=5.0'", file=sys.stderr)
    raise

_LOG = logging.getLogger("seed_incidents")


@dataclass
class _Incident:
    """One IncidentAtom to seed.

    ``atom_id`` is deterministic so MERGE-ing is idempotent. ``repo``
    matches the ``ChangeAtom.repo`` shape (``owner/name``) so the
    repo-affinity filter in ``_fetch_recent_incidents`` picks it up.
    """

    atom_id: str
    repo: str
    summary: str
    severity: str
    days_ago: int


_INCIDENTS: list[_Incident] = [
    _Incident(
        atom_id="inc_demo_001_payment_duplicate_charge",
        repo="jimil-ct/brain-payment-api",
        severity="high",
        days_ago=9,
        summary=(
            "INC-001 P1 — Stripe charge endpoint double-billed 142 customers over "
            "47 minutes after a gateway timeout retry path bypassed the "
            "idempotency-key check. Root cause: DB update failed AFTER successful "
            "gateway charge, retry loop treated DB error as transient gateway "
            "failure and re-invoked Stripe. Fix: narrow retry to TimeoutError/"
            "ConnectionError on the gateway call only; let DB failures surface."
        ),
    ),
    _Incident(
        atom_id="inc_demo_002_payment_idempotency_collision",
        repo="jimil-ct/brain-payment-api",
        severity="medium",
        days_ago=22,
        summary=(
            "INC-002 P2 — Idempotency-key reuse across different amounts silently "
            "returned the original payment's status, masking a duplicate-charge "
            "attempt against a refunded payment. Hardened create_payment_intent "
            "to raise ValueError on (key, amount/currency) mismatch."
        ),
    ),
    _Incident(
        atom_id="inc_demo_003_auth_session_fixation",
        repo="jimil-ct/brain-auth-service",
        severity="critical",
        days_ago=5,
        summary=(
            "INC-003 P1 — Session token did not rotate on privilege escalation "
            "(role change from member→owner). An attacker who obtained a member's "
            "token before the rotation could continue as owner. Fix: revoke "
            "all sessions on role change and force re-auth."
        ),
    ),
    _Incident(
        atom_id="inc_demo_004_auth_password_reset_replay",
        repo="jimil-ct/brain-auth-service",
        severity="high",
        days_ago=14,
        summary=(
            "INC-004 P2 — Password-reset link could be replayed after use; the "
            "one-shot flag was set in application code but not enforced at the "
            "DB level. 3 accounts compromised. Fix: unique partial index on "
            "(token) WHERE used_at IS NULL + check-on-use in a transaction."
        ),
    ),
    _Incident(
        atom_id="inc_demo_005_encryption_kek_clobber",
        repo="jimil-ct/brain-demo-platform",
        severity="critical",
        days_ago=18,
        summary=(
            "INC-005 P0 — eNote encryption rollout halted: key-rotation script "
            "overwrote the production KEK env var instead of appending the new "
            "version, rendering ~3.2k documents undecryptable for 4 hours until "
            "the previous KEK was restored from KMS. Fix: KEK rotation must "
            "publish new key version alongside the existing one and only "
            "decommission after a full re-encrypt sweep."
        ),
    ),
    _Incident(
        atom_id="inc_demo_006_encryption_aad_missing",
        repo="jimil-ct/brain-demo-platform",
        severity="high",
        days_ago=30,
        summary=(
            "INC-006 P2 — AES-256-GCM envelope encryption shipped without AAD "
            "binding the ciphertext to document_id + org_id; allowed a "
            "cross-tenant decrypt under a valid key for a different document. "
            "Fix: always bind {document_id, org_id, kek_id} as AAD; reject "
            "envelopes whose AAD doesn't match on decrypt."
        ),
    ),
]


_MERGE_INCIDENT = """
MERGE (n:Atom {id: $atom_id})
ON CREATE SET n.created_at = datetime()
SET n.type           = 'incident',
    n:IncidentAtom,
    n.org_id         = $org_id,
    n.repo           = $repo,
    n.summary        = $summary,
    n.severity       = $severity,
    n.source_system  = 'seed_script',
    n.confidence     = 0.9,
    n.event_time     = $event_time,
    n.ingest_time    = datetime(),
    n.schema_version = 1,
    n.atom_id        = $atom_id
RETURN n.id AS id
"""


def _run(args: argparse.Namespace) -> int:
    driver = GraphDatabase.driver(args.neo4j_uri, auth=(args.neo4j_user, args.neo4j_pass))
    now = datetime.now(timezone.utc)
    seeded = 0
    try:
        with driver.session() as session:
            for inc in _INCIDENTS:
                event_time = now - timedelta(days=inc.days_ago)
                session.run(
                    _MERGE_INCIDENT,
                    atom_id=inc.atom_id,
                    org_id=args.org_id,
                    repo=inc.repo,
                    summary=inc.summary,
                    severity=inc.severity,
                    event_time=event_time,
                )
                seeded += 1
                _LOG.info("seeded %s (%s, %s, %dd ago)", inc.atom_id, inc.severity, inc.repo, inc.days_ago)
    finally:
        driver.close()
    _LOG.info("done — %d incident atom(s) seeded", seeded)
    return 0


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    p.add_argument("--org-id", type=int, default=1)
    p.add_argument("--neo4j-uri", default="bolt://localhost:7687")
    p.add_argument("--neo4j-user", default="neo4j")
    p.add_argument(
        "--neo4j-pass",
        default=os.environ.get("NEO4J_PASSWORD") or os.environ.get("NEO4J_PASS") or "",
    )
    return p.parse_args()


def main() -> int:
    args = _parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    if not args.neo4j_pass:
        print("error: --neo4j-pass not provided and NEO4J_PASSWORD/NEO4J_PASS unset", file=sys.stderr)
        return 2
    return _run(args)


if __name__ == "__main__":
    sys.exit(main())
