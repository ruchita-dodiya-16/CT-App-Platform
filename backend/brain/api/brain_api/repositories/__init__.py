"""Data-access layer (Neo4j, Postgres, Redis, Redpanda).

Route handlers and services must not embed storage logic; use these
repositories or the thin client singletons they expose.
"""

from brain_api.repositories.neo4j_repository import Neo4jClient, neo4j_client
from brain_api.repositories.postgres import SessionLocal, engine, get_db_session
from brain_api.repositories.raw_events_repository import RawEventsRepository
from brain_api.repositories.redis_repository import RedisClient, redis_client
from brain_api.repositories.redpanda_repository import RedpandaProducer, redpanda_producer

__all__ = [
    "Neo4jClient",
    "RawEventsRepository",
    "RedisClient",
    "RedpandaProducer",
    "SessionLocal",
    "engine",
    "get_db_session",
    "neo4j_client",
    "redis_client",
    "redpanda_producer",
]
