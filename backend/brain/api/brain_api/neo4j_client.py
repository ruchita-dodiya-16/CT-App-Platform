"""Backward-compatible re-export. Prefer ``brain_api.repositories.neo4j_repository``."""

from brain_api.repositories.neo4j_repository import Neo4jClient, neo4j_client

__all__ = ["Neo4jClient", "neo4j_client"]
