"""Backward-compatible re-export. Prefer ``brain_api.repositories.postgres``."""

from brain_api.repositories.postgres import SessionLocal, engine, get_db_session

__all__ = ["SessionLocal", "engine", "get_db_session"]
