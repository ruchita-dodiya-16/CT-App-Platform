#!/usr/bin/env python3
"""
brain-init — idempotent stack bootstrap.

Runs inside the brain-api container as the `brain-init` Docker Compose service.
Connects to every storage backend via the Docker network — no docker exec needed.

Operations (all idempotent):
  1. Neo4j   — apply init.cypher + materialized_views.cypher (CREATE ... IF NOT EXISTS)
  2. Postgres — apply migration SQL files (CREATE TABLE IF NOT EXISTS, etc.)
  3. Redpanda — create topics declared in redpanda/topics.yaml
  4. MinIO    — create buckets declared in minio/buckets.json

Exit code 0 = success (Docker Compose marks brain-init as completed_successfully).
Exit code 1 = unrecoverable error (Docker Compose restart: on-failure retries).
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import yaml

INFRA = Path("/infra")

# ── connection config (env vars injected by brain-init service) ───────────────
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://neo4j-brain:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASS = os.getenv("NEO4J_PASSWORD", "brain-neo4j-please-change")

PGB_HOST = os.getenv("PGB_HOST", "postgres-brain")
PGB_PORT = int(os.getenv("PGB_PORT", "5432"))
PGB_USER = os.getenv("PGB_USER", "brain_user")
PGB_PASS = os.getenv("PGB_PASSWORD", "brain_pass")
PGB_DB = os.getenv("PGB_DATABASE", "brain")

KAFKA_BOOTSTRAP = os.getenv("REDPANDA_BOOTSTRAP", "redpanda:9092")

MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "minio:9000")
MINIO_ACCESS = os.getenv("MINIO_ACCESS_KEY", "brainminio")
MINIO_SECRET = os.getenv("MINIO_SECRET_KEY", "brainminio-please-change")

# ── colour helpers ────────────────────────────────────────────────────────────
GRN = "\033[0;32m"
YEL = "\033[0;33m"
CYN = "\033[0;36m"
NC = "\033[0m"


def ok(msg: str) -> None:
    print(f"  {GRN}✓{NC} {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"  {YEL}!{NC} {msg}", flush=True)


def step(msg: str) -> None:
    print(f"{CYN}▶ {msg}{NC}", flush=True)


def die(msg: str) -> None:
    print(f"\n✗ FATAL: {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


# ── 1. Neo4j schema ───────────────────────────────────────────────────────────
def apply_neo4j() -> None:
    step("Apply Neo4j schema (init.cypher + materialized_views.cypher)")
    from neo4j import GraphDatabase
    from neo4j import exceptions as neo4j_exc

    try:
        driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASS))
    except Exception as e:
        die(f"Cannot connect to Neo4j at {NEO4J_URI}: {e}")

    try:
        with driver.session() as session:
            for fname in ("neo4j/init.cypher", "neo4j/materialized_views.cypher"):
                path = INFRA / fname
                if not path.exists():
                    warn(f"{fname} not found — skipping")
                    continue

                text = path.read_text()
                # Strip // comment lines, split on semicolons, skip blank chunks.
                # The neo4j Python driver does not handle // comments in session.run().
                raw_stmts = text.split(";")
                stmts = []
                for s in raw_stmts:
                    # Remove comment lines and blank lines
                    body = "\n".join(
                        line for line in s.splitlines() if line.strip() and not line.strip().startswith("//")
                    ).strip()
                    if body:
                        stmts.append(body)

                errors = 0
                for stmt in stmts:
                    try:
                        session.run(stmt).consume()
                    except neo4j_exc.Neo4jError as e:
                        warn(f"  {fname}: {e.message}")
                        errors += 1

                if errors:
                    warn(f"{fname} — {errors} statement(s) with warnings (already-existing constraints are harmless)")
                else:
                    ok(fname)
    finally:
        driver.close()


# ── 2. Postgres migrations ────────────────────────────────────────────────────
def apply_postgres() -> None:
    step("Apply Postgres migrations")
    import psycopg

    try:
        conn = psycopg.connect(
            host=PGB_HOST,
            port=PGB_PORT,
            user=PGB_USER,
            password=PGB_PASS,
            dbname=PGB_DB,
            autocommit=False,
        )
    except Exception as e:
        die(f"Cannot connect to Postgres at {PGB_HOST}:{PGB_PORT}: {e}")

    migrations_dir = INFRA / "postgres/migrations"
    if not migrations_dir.exists():
        warn("postgres/migrations/ not found — skipping")
        conn.close()
        return

    with conn:
        for sql_file in sorted(migrations_dir.glob("*.sql")):
            sql = sql_file.read_text()
            try:
                with conn.transaction():
                    conn.execute(sql)
                ok(sql_file.name)
            except Exception as e:
                # Statements use IF NOT EXISTS / IF EXISTS so most failures are
                # "already applied" which are harmless.
                warn(f"{sql_file.name}: {e} (likely already applied)")


# ── 3. Redpanda topics ────────────────────────────────────────────────────────
async def create_redpanda_topics() -> None:
    step("Create Redpanda topics")
    from aiokafka.admin import AIOKafkaAdminClient, NewTopic

    topics_file = INFRA / "redpanda/topics.yaml"
    if not topics_file.exists():
        warn("redpanda/topics.yaml not found — skipping")
        return

    spec = yaml.safe_load(topics_file.read_text())
    defaults = spec.get("defaults", {})
    topic_specs = spec.get("topics", [])

    admin = AIOKafkaAdminClient(bootstrap_servers=KAFKA_BOOTSTRAP)
    try:
        await admin.start()
    except Exception as e:
        die(f"Cannot connect to Redpanda at {KAFKA_BOOTSTRAP}: {e}")

    created = existed = failed = 0
    try:
        for t in topic_specs:
            name = t["name"]
            partitions = t.get("partitions", defaults.get("partitions", 3))
            replication = t.get("replication", defaults.get("replication", 1))
            retention = t.get("retention_ms", defaults.get("retention_ms", 604800000))

            try:
                await admin.create_topics(
                    [
                        NewTopic(
                            name=name,
                            num_partitions=partitions,
                            replication_factor=replication,
                            topic_configs={"retention.ms": str(retention)},
                        )
                    ]
                )
                created += 1
            except Exception as e:
                err_lower = str(e).lower()
                if any(x in err_lower for x in ("already_exist", "already exist", "topicalreadyexist")):
                    existed += 1
                else:
                    warn(f"  {name}: {e}")
                    failed += 1
    finally:
        await admin.close()

    ok(f"topics — created: {created}, already existed: {existed}" + (f", failed: {failed}" if failed else ""))


# ── 4. MinIO buckets ──────────────────────────────────────────────────────────
def ensure_minio_buckets() -> None:
    step("Ensure MinIO buckets")
    from minio import Minio
    from minio.error import S3Error

    buckets_file = INFRA / "minio/buckets.json"
    if not buckets_file.exists():
        warn("minio/buckets.json not found — skipping")
        return

    spec = json.loads(buckets_file.read_text())
    bucket_names = [b["name"] for b in spec.get("buckets", [])]

    try:
        client = Minio(MINIO_ENDPOINT, access_key=MINIO_ACCESS, secret_key=MINIO_SECRET, secure=False)
    except Exception as e:
        die(f"Cannot create MinIO client for {MINIO_ENDPOINT}: {e}")

    for name in bucket_names:
        try:
            if client.bucket_exists(name):
                ok(f"{name} (already exists)")
            else:
                client.make_bucket(name)
                ok(f"{name} (created)")
        except S3Error as e:
            warn(f"{name}: {e}")


# ── entrypoint ────────────────────────────────────────────────────────────────
def main() -> None:
    print(f"\n{CYN}━━━ brain-init ━━━{NC}\n", flush=True)

    apply_neo4j()
    apply_postgres()
    asyncio.run(create_redpanda_topics())
    ensure_minio_buckets()

    print(f"\n{GRN}✓ brain-init complete{NC}\n", flush=True)


if __name__ == "__main__":
    main()
